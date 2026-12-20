"""
JPEG-LS (ITU-T T.87 / ISO-IEC 14495-1), modo lossless, 8 bits, 1 componente.

Implementa a cadeia completa:

  * preditor escolhido de entre os 8 modos (os 7 do JPEG lossless mais o
    MED do JPEG-LS), corrigido pelo bias do contexto. Sem `mode`, os 8
    residuos sao calculados de uma vez com numpy e fica o de menor
    entropia; o modo escolhido vai num byte do cabecalho;
  * quantificacao dos gradientes locais (D1, D2, D3) em 9 niveis ->
    365 contextos, com simetria de sinal;
  * modelacao adaptativa por contexto (A, B, C, N) com RESET = 64;
  * codificacao Golomb-Rice com parametro k adaptativo e escape limitado;
  * modo de corrida (run mode) com o array J e codificacao da amostra de
    interrupcao nos contextos 365/366.

Nota: e uma implementacao didactica, bit-exacta no sentido
encode/decode (roundtrip garantido), mas *nao* se garante que a stream
seja interoperavel com um descodificador T.87 de referencia -- o
contentor aqui e o do pacote, nao o do JPEG.

Formato do modelo:
    uint  n_simbolos_originais
    uint  width
    byte  maxval
"""

from __future__ import annotations

from typing import List, Tuple

try:
    import numpy as _np
except ImportError:
    _np = None

from .base import BaseCodec, BaseModel, get_uint, put_uint
from .bitio import BitReader, BitWriter, golomb_decode, golomb_encode
from ._image import ImageView, geometry, med

J = [0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3,
     4, 4, 5, 5, 6, 6, 7, 7, 8, 9, 10, 11, 12, 13, 14, 15]

# Os 7 preditores do JPEG lossless (ITU-T T.81, anexo H) mais o MED do
# JPEG-LS. "/2" e deslocamento aritmetico de 1 bit, como no standard.
PREDICTORS = {
    1: ("A", lambda a, b, c: a),
    2: ("B", lambda a, b, c: b),
    3: ("C", lambda a, b, c: c),
    4: ("A+B-C", lambda a, b, c: a + b - c),
    5: ("A+(B-C)/2", lambda a, b, c: a + ((b - c) >> 1)),
    6: ("B+(A-C)/2", lambda a, b, c: b + ((a - c) >> 1)),
    7: ("(A+B)/2", lambda a, b, c: (a + b) >> 1),
    8: ("MED", lambda a, b, c: med(a, b, c)),
}
MODO_MED = 8

T1, T2, T3 = 3, 7, 21
RESET = 64
MIN_C, MAX_C = -128, 127
N_CONTEXTS = 367          # 0..364 regulares + 365/366 para o run mode


def residuos_preditores(data: bytes, width: int, height: int | None = None):
    """Residuos dos 8 preditores de uma vez, com numpy.

    Devolve {modo: array uint8 (altura-1, largura-1)} do interior da imagem
    (a primeira linha e a primeira coluna ficam de fora: la os vizinhos nao
    existem e as regras de fronteira nao mudam a escolha do modo).
    """
    if _np is None:
        raise ImportError("residuos_preditores precisa de numpy")
    n = len(data)
    if height is None:
        height = (n + width - 1) // width if width else 0
    if width < 2 or height < 2:
        return {}
    bruto = data[:width * height]
    if len(bruto) < width * height:
        bruto = bytes(bruto) + bytes(width * height - len(bruto))
    im = _np.frombuffer(bruto, dtype=_np.uint8).reshape(height, width).astype(_np.int32)

    x = im[1:, 1:]
    a = im[1:, :-1]          # W
    b = im[:-1, 1:]          # N
    c = im[:-1, :-1]         # NW
    plano = a + b - c
    menor = _np.minimum(a, b)
    maior = _np.maximum(a, b)
    medv = _np.where(c >= maior, menor, _np.where(c <= menor, maior, plano))
    preds = {
        1: a, 2: b, 3: c, 4: plano,
        5: a + ((b - c) >> 1),
        6: b + ((a - c) >> 1),
        7: (a + b) >> 1,
        8: medv,
    }
    return {m: ((x - pr) & 0xFF).astype(_np.uint8) for m, pr in preds.items()}


def entropias_preditores(data: bytes, width: int, height: int | None = None):
    """{modo: (nome, entropia em bits/simbolo)} -- tabela para o relatorio."""
    out = {}
    for m, res in residuos_preditores(data, width, height).items():
        cont = _np.bincount(res.reshape(-1), minlength=256)
        pr = cont[cont > 0] / res.size
        out[m] = (PREDICTORS[m][0], float(-(pr * _np.log2(pr)).sum() + 0.0))
    return out


def melhor_preditor(data: bytes, width: int, height: int | None = None) -> int:
    """Modo 1..8 com menor entropia do residuo (8 = MED se nao der para medir)."""
    if _np is None:
        return MODO_MED
    try:
        tab = entropias_preditores(data, width, height)
    except Exception:
        return MODO_MED
    if not tab:
        return MODO_MED
    return min(tab, key=lambda m: (tab[m][1], m))


def _quantize(d: int) -> int:
    """Quantificacao de um gradiente em 9 niveis (-4..4)."""
    if d <= -T3:
        return -4
    if d <= -T2:
        return -3
    if d <= -T1:
        return -2
    if d < 0:
        return -1
    if d == 0:
        return 0
    if d < T1:
        return 1
    if d < T2:
        return 2
    if d < T3:
        return 3
    return 4


class _Context:
    """Estado adaptativo partilhado pelo codificador e descodificador."""

    __slots__ = ("maxval", "range", "qbpp", "bpp", "limit",
                 "A", "B", "C", "N", "Nn", "run_index")

    def __init__(self, maxval: int = 255) -> None:
        self.maxval = maxval
        self.range = maxval + 1
        self.qbpp = max(1, (self.range - 1).bit_length())
        self.bpp = max(2, maxval.bit_length())
        self.limit = 2 * (self.bpp + max(8, self.bpp))
        a_init = max(2, (self.range + 32) // 64)
        self.A: List[int] = [a_init] * N_CONTEXTS
        self.B: List[int] = [0] * N_CONTEXTS
        self.C: List[int] = [0] * N_CONTEXTS
        self.N: List[int] = [1] * N_CONTEXTS
        self.Nn: List[int] = [0] * N_CONTEXTS
        self.run_index = 0

    # -- parametro de Rice -------------------------------------------------
    def rice_k(self, q: int, target: int | None = None) -> int:
        a = self.A[q] if target is None else target
        k = 0
        n = self.N[q]
        while (n << k) < a:
            k += 1
        return k

    # -- actualizacoes ------------------------------------------------------
    def update_regular(self, q: int, errval: int) -> None:
        self.B[q] += errval
        self.A[q] += abs(errval)
        if self.N[q] == RESET:
            self.A[q] >>= 1
            b = self.B[q]
            self.B[q] = b >> 1 if b >= 0 else -((1 - b) >> 1)
            self.N[q] >>= 1
        self.N[q] += 1
        # correccao de bias
        if self.B[q] <= -self.N[q]:
            self.B[q] += self.N[q]
            if self.C[q] > MIN_C:
                self.C[q] -= 1
            if self.B[q] <= -self.N[q]:
                self.B[q] = -self.N[q] + 1
        elif self.B[q] > 0:
            self.B[q] -= self.N[q]
            if self.C[q] < MAX_C:
                self.C[q] += 1
            if self.B[q] > 0:
                self.B[q] = 0

    def update_run_interruption(self, q: int, errval: int, emerrval: int,
                                ritype: int) -> None:
        if errval < 0:
            self.Nn[q] += 1
        self.A[q] += (emerrval + 1 - ritype) >> 1
        if self.N[q] == RESET:
            self.A[q] >>= 1
            self.N[q] >>= 1
            self.Nn[q] >>= 1
        self.N[q] += 1

    # -- mapeamentos --------------------------------------------------------
    def regular_flip(self, q: int, k: int) -> bool:
        """Condicao do mapeamento alternativo de erro (T.87 A.5.2)."""
        return k == 0 and 2 * self.B[q] <= -self.N[q]

    def ri_regime1(self, q: int, k: int) -> bool:
        """True se o 'map' e 1 para erros positivos (em vez de negativos)."""
        return k == 0 and 2 * self.Nn[q] < self.N[q]


def _map_error(errval: int, flip: bool) -> int:
    if flip:
        return 2 * errval + 1 if errval >= 0 else -2 * (errval + 1)
    return 2 * errval if errval >= 0 else -2 * errval - 1


def _unmap_error(merrval: int, flip: bool) -> int:
    if flip:
        return (merrval - 1) // 2 if merrval % 2 else -(merrval // 2) - 1
    return merrval // 2 if merrval % 2 == 0 else -((merrval + 1) // 2)


class JPEGLSModel(BaseModel):
    """Geometria da imagem + profundidade + modo do preditor (1..8)."""

    __slots__ = ("length", "width", "height", "maxval", "mode")

    def __init__(self, length: int, width: int, maxval: int = 255,
                 mode: int = MODO_MED) -> None:
        self.length = length
        self.width, self.height = geometry(length, width)
        self.maxval = maxval
        if mode not in PREDICTORS:
            raise ValueError(f"modo de preditor invalido: {mode} (1..8)")
        self.mode = mode

    @classmethod
    def from_data(cls, data: bytes, width: int | None = None, maxval: int = 255,
                  mode: int | None = None, **params) -> "JPEGLSModel":
        w, h = geometry(len(data), width or 0)
        if mode is None:                      # escolhe o de menor entropia
            mode = melhor_preditor(data, w, h)
        return cls(len(data), w, maxval, mode)

    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["JPEGLSModel", int]:
        length, offset = get_uint(data, offset)
        width, offset = get_uint(data, offset)
        maxval = data[offset]
        mode = data[offset + 1]
        return cls(length, width, maxval, mode), offset + 2

    def to_bytes(self) -> bytes:
        return (put_uint(self.length) + put_uint(self.width)
                + bytes([self.maxval, self.mode]))

    def predictor(self):
        """(nome, funcao) do preditor escolhido."""
        return PREDICTORS[self.mode]


class JPEGLSCodec(BaseCodec):
    name = "jpegls"
    codec_id = 9
    model_cls = JPEGLSModel

    def __init__(self, width: int | None = None, maxval: int = 255,
                 mode: int | None = None, **params) -> None:
        super().__init__(width=width, maxval=maxval, mode=mode, **params)

    # ------------------------------------------------------------------
    # comparacao dos 8 modos
    # ------------------------------------------------------------------
    def comparar_modos(self, data: bytes) -> dict:
        """{modo: (nome, entropia, bytes)} -- codifica mesmo nos 8 modos.

        A seleccao automatica usa so a entropia do residuo (barata, uma
        passagem de numpy). Isto mede os bits a serio: o JPEG-LS codifica com
        365 contextos e Golomb-Rice, por isso a ordem pode nao ser a mesma.
        """
        w = self.params.get("width")
        tab = {}
        try:
            ent = entropias_preditores(data, *geometry(len(data), w or 0))
        except Exception:
            ent = {}
        for m in sorted(PREDICTORS):
            nome = PREDICTORS[m][0]
            n = len(type(self)(width=w, maxval=self.params.get("maxval", 255),
                               mode=m).encode(data))
            tab[m] = (nome, ent.get(m, (nome, float("nan")))[1], n)
        return tab

    # ------------------------------------------------------------------
    # contexto regular
    # ------------------------------------------------------------------
    @staticmethod
    def _context(a: int, b: int, c: int, d: int) -> Tuple[int, int]:
        q1 = _quantize(d - b)
        q2 = _quantize(b - c)
        q3 = _quantize(c - a)
        q = 81 * q1 + 9 * q2 + q3
        if q < 0:
            return -q, -1
        return q, 1

    # ------------------------------------------------------------------
    # modo de corrida
    # ------------------------------------------------------------------
    @staticmethod
    def _encode_run(bw: BitWriter, st: _Context, count: int, eol: bool) -> None:
        while count >= (1 << J[st.run_index]):
            bw.write_bit(1)
            count -= 1 << J[st.run_index]
            if st.run_index < 31:
                st.run_index += 1
        if eol:
            if count > 0:
                bw.write_bit(1)
        else:
            bw.write_bit(0)
            bw.write_bits(count, J[st.run_index])
            if st.run_index > 0:
                st.run_index -= 1

    @staticmethod
    def _decode_run(br: BitReader, st: _Context, remaining: int) -> Tuple[int, bool]:
        count = 0
        while True:
            if br.read_bit() == 1:
                block = 1 << J[st.run_index]
                if count + block > remaining:
                    return remaining, True            # marcador de fim de linha
                count += block
                if st.run_index < 31:
                    st.run_index += 1
                if count == remaining:
                    return count, True                # corrida acabou certa
            else:
                count += br.read_bits(J[st.run_index])
                if st.run_index > 0:
                    st.run_index -= 1
                return count, False

    def _encode_ri(self, bw: BitWriter, st: _Context, value: int, a: int, b: int) -> None:
        ritype = 1 if a == b else 0
        px = a if ritype else b
        sign = -1 if (ritype == 0 and a > b) else 1
        errval = sign * (value - px)
        if errval < 0:
            errval += st.range
        if errval >= (st.range + 1) // 2:
            errval -= st.range
        q = 365 + ritype
        target = st.A[365] if ritype == 0 else st.A[366] + (st.N[366] >> 1)
        k = st.rice_k(q, target)
        if st.ri_regime1(q, k):
            map_ = 1 if errval > 0 else 0
        else:
            map_ = 1 if errval < 0 else 0
        emerrval = 2 * abs(errval) - ritype - map_
        golomb_encode(bw, emerrval, k, st.limit - J[st.run_index] - 1, st.qbpp)
        st.update_run_interruption(q, errval, emerrval, ritype)

    def _decode_ri(self, br: BitReader, st: _Context, a: int, b: int) -> int:
        ritype = 1 if a == b else 0
        px = a if ritype else b
        sign = -1 if (ritype == 0 and a > b) else 1
        q = 365 + ritype
        target = st.A[365] if ritype == 0 else st.A[366] + (st.N[366] >> 1)
        k = st.rice_k(q, target)
        regime1 = st.ri_regime1(q, k)
        emerrval = golomb_decode(br, k, st.limit - J[st.run_index] - 1, st.qbpp)
        t = emerrval + ritype
        if regime1:
            errval = (t + 1) // 2 if t % 2 else -(t // 2)
        else:
            errval = -((t + 1) // 2) if t % 2 else t // 2
        st.update_run_interruption(q, errval, emerrval, ritype)
        value = px + sign * errval
        if value < 0:
            value += st.range
        elif value > st.maxval:
            value -= st.range
        return value

    # ------------------------------------------------------------------
    # varrimento
    # ------------------------------------------------------------------
    def encode_payload(self, data: bytes, model: JPEGLSModel) -> bytes:
        img = ImageView(model.width, model.height, model.length, data)
        st = _Context(model.maxval)
        pred = PREDICTORS[model.mode][1]
        bw = BitWriter()
        width, length = model.width, model.length

        for y in range(model.height):
            base = y * width
            row_end = min(width, length - base)
            x = 0
            while x < row_end:
                idx = base + x
                a, b, c, d = img.neighbours(x, y)
                q, sign = self._context(a, b, c, d)

                if q == 0:                                   # ---- run mode
                    count = 0
                    while x + count < row_end and img[base + x + count] == a:
                        count += 1
                    eol = (x + count) >= row_end
                    self._encode_run(bw, st, count, eol)
                    x += count
                    if not eol:
                        na, nb, _nc, _nd = img.neighbours(x, y)
                        self._encode_ri(bw, st, img[base + x], na, nb)
                        x += 1
                    continue

                # ---- modo regular
                px = pred(a, b, c) + sign * st.C[q]
                px = 0 if px < 0 else (st.maxval if px > st.maxval else px)
                errval = sign * (img[idx] - px)
                if errval < 0:
                    errval += st.range
                if errval >= (st.range + 1) // 2:
                    errval -= st.range
                k = st.rice_k(q)
                merrval = _map_error(errval, st.regular_flip(q, k))
                golomb_encode(bw, merrval, k, st.limit, st.qbpp)
                st.update_regular(q, errval)
                x += 1

        return bw.getvalue()

    def decode_payload(self, payload: bytes, model: JPEGLSModel) -> bytes:
        img = ImageView(model.width, model.height, model.length)
        st = _Context(model.maxval)
        pred = PREDICTORS[model.mode][1]
        br = BitReader(payload)
        width, length = model.width, model.length

        for y in range(model.height):
            base = y * width
            row_end = min(width, length - base)
            x = 0
            while x < row_end:
                idx = base + x
                a, b, c, d = img.neighbours(x, y)
                q, sign = self._context(a, b, c, d)

                if q == 0:                                   # ---- run mode
                    count, eol = self._decode_run(br, st, row_end - x)
                    for i in range(count):
                        img[base + x + i] = a
                    x += count
                    if not eol:
                        na, nb, _nc, _nd = img.neighbours(x, y)
                        img[base + x] = self._decode_ri(br, st, na, nb)
                        x += 1
                    continue

                # ---- modo regular
                px = pred(a, b, c) + sign * st.C[q]
                px = 0 if px < 0 else (st.maxval if px > st.maxval else px)
                k = st.rice_k(q)
                merrval = golomb_decode(br, k, st.limit, st.qbpp)
                errval = _unmap_error(merrval, st.regular_flip(q, k))
                st.update_regular(q, errval)
                value = px + sign * errval
                if value < 0:
                    value += st.range
                elif value > st.maxval:
                    value -= st.range
                img[idx] = value
                x += 1

        return img.tobytes()
