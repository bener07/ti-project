"""
JPEG-LS (ITU-T T.87 / ISO-IEC 14495-1), modo lossless, 8 bits, 1 componente.

Implementa a cadeia completa:

  * preditor MED corrigido pelo bias do contexto;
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

from .base import BaseCodec, BaseModel, get_uint, put_uint
from .bitio import BitReader, BitWriter, golomb_decode, golomb_encode
from ._image import ImageView, geometry, med

J = [0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3,
     4, 4, 5, 5, 6, 6, 7, 7, 8, 9, 10, 11, 12, 13, 14, 15]

T1, T2, T3 = 3, 7, 21
RESET = 64
MIN_C, MAX_C = -128, 127
N_CONTEXTS = 367          # 0..364 regulares + 365/366 para o run mode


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
    """Geometria da imagem + profundidade."""

    __slots__ = ("length", "width", "height", "maxval")

    def __init__(self, length: int, width: int, maxval: int = 255) -> None:
        self.length = length
        self.width, self.height = geometry(length, width)
        self.maxval = maxval

    @classmethod
    def from_data(cls, data: bytes, width: int | None = None, maxval: int = 255,
                  **params) -> "JPEGLSModel":
        return cls(len(data), width or 0, maxval)

    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["JPEGLSModel", int]:
        length, offset = get_uint(data, offset)
        width, offset = get_uint(data, offset)
        maxval = data[offset]
        return cls(length, width, maxval), offset + 1

    def to_bytes(self) -> bytes:
        return put_uint(self.length) + put_uint(self.width) + bytes([self.maxval])


class JPEGLSCodec(BaseCodec):
    name = "jpegls"
    codec_id = 9
    model_cls = JPEGLSModel

    def __init__(self, width: int | None = None, maxval: int = 255, **params) -> None:
        super().__init__(width=width, maxval=maxval, **params)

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
                px = med(a, b, c) + sign * st.C[q]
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
                px = med(a, b, c) + sign * st.C[q]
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
