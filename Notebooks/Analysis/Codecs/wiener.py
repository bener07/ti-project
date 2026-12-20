"""
Preditor linear optimo (Wiener) com coeficientes ajustados por minimos
quadrados a imagem inteira.

    pred(x,y) = sum_i c_i * I(x + dx_i, y + dy_i)

Os taps sao configuraveis e causais. Por omissao sao os 4 vizinhos
imediatos (W, N, NW, NE) mais os de distancia 2 (WW, NN, NWNW) -- estes
ultimos valem ~0.006 bpp no conjunto Brodatz.

Com `period="auto"` acrescenta ainda taps *periodicos* (0,-P), (-P,0),
(-P,-P), uteis em texturas com padrao exactamente repetido. Esta desligado
por omissao: em texturas naturais a autocorrelacao nao tem picos e a
deteccao nao encontra periodo nenhum (devolve 0).

Os coeficientes sao quantizados em virgula fixa (Q bits) e vao no
cabecalho, por isso a descodificacao nao precisa de refazer o ajuste --
e um metodo *forward adaptive*. Custo: ~2 bytes por tap.

Nas margens (onde algum tap cai fora da zona causal) usa-se o preditor MED,
exactamente como no LOCO-I. O teste e identico nos dois sentidos.

Formato do modelo:
    uint  n_simbolos_originais
    uint  width
    byte  Q (bits fraccionarios)
    uint  n_taps
    por tap: int dy, int dx, int coeficiente (zig-zag + LEB128)
"""

from __future__ import annotations

from typing import List, Sequence, Tuple

try:
    import numpy as _np
except ImportError:
    _np = None

from .base import BaseCodec, BaseModel, get_int, get_uint, put_int, put_uint
from ._image import ImageView, geometry, med

Q_DEFAULT = 12
TAPS_VIZINHOS: List[Tuple[int, int]] = [(0, -1), (-1, 0), (-1, -1), (-1, 1)]
# Taps por omissao: os 4 vizinhos imediatos mais os de distancia 2 (WW, NN,
# NWNW). Medido no conjunto Brodatz: com eles 5.658 bpp, sem eles 5.664.
TAPS_PADRAO: List[Tuple[int, int]] = TAPS_VIZINHOS + [(0, -2), (-2, 0), (-2, -2)]


# ---------------------------------------------------------------------------
# deteccao do periodo e ajuste
# ---------------------------------------------------------------------------
def periodo_dominante(data: bytes, width: int, height: int,
                      minimo: int = 2, maximo: int | None = None) -> int:
    """Primeiro pico da autocorrelacao media das linhas (0 se nao houver)."""
    if _np is None or height < 2 or width < 8:
        return 0
    bruto = data[:width * height]
    if len(bruto) < width * height:                 # ultima linha incompleta
        bruto = bytes(bruto) + bytes(width * height - len(bruto))
    a = _np.frombuffer(bruto, dtype=_np.uint8).reshape(height, width)
    x = a.astype(float) - a.mean()
    f = _np.fft.rfft(x, axis=1)
    ac = _np.fft.irfft((f * f.conj()).real, axis=1).mean(0)
    topo = maximo or min(width // 2, 128)
    if topo <= minimo:
        return 0
    janela = ac[minimo:topo]
    if janela.size == 0 or ac[0] <= 0:
        return 0
    pico = float(janela.max())
    if pico <= 0.3 * ac[0]:
        return 0
    # o primeiro pico forte, nao o maior: a autocorrelacao de um padrao de
    # periodo P tem picos em P, 2P, 3P... e o ruido pode fazer ganhar um
    # multiplo. O periodo e o menor lag que la chega.
    for i in range(1, janela.size - 1):
        if (janela[i] >= 0.8 * pico
                and janela[i] >= janela[i - 1] and janela[i] >= janela[i + 1]):
            return i + minimo
    return 0        # autocorrelacao sem picos: nao ha periodo nenhum


def _ajusta(data: bytes, width: int, height: int,
            taps: Sequence[Tuple[int, int]], q: int) -> List[int]:
    """Minimos quadrados -> coeficientes em virgula fixa (Q bits)."""
    dy_min = min(dy for dy, _ in taps)
    dx_min = min(dx for _, dx in taps)
    dx_max = max(dx for _, dx in taps)
    y0 = -dy_min
    x0 = max(0, -dx_min)
    x1 = width - max(0, dx_max)
    if y0 >= height or x0 >= x1:
        return [0] * len(taps)

    n = len(taps)
    if _np is not None:
        a = _np.frombuffer(data[:width * height], dtype=_np.uint8)
        if a.size < width * height:
            a = _np.concatenate([a, _np.zeros(width * height - a.size, _np.uint8)])
        a = a.reshape(height, width).astype(_np.float64)
        y = a[y0:, x0:x1].ravel()
        cols = [a[y0 + dy:height + dy, x0 + dx:x1 + dx].ravel() for dy, dx in taps]
        X = _np.stack(cols, axis=1)
    else:
        # sem numpy: ajusta numa subamostra (os coeficientes vao no header,
        # por isso o descodificador nao se importa com o que foi usado aqui)
        passo = max(1, (height - y0) * (x1 - x0) // 20000)
        linhas, alvo = [], []
        k = 0
        for yy in range(y0, height):
            for xx in range(x0, x1):
                k += 1
                if k % passo:
                    continue
                linhas.append([data[(yy + dy) * width + xx + dx] for dy, dx in taps])
                alvo.append(data[yy * width + xx])
        if not linhas:
            return [0] * n
        X, y = linhas, alvo

    # equacoes normais com ridge pequeno
    if _np is not None:
        G = X.T @ X
        b = X.T @ y
        G = G + _np.eye(n) * (1e-6 * (G.trace() + 1.0))
        try:
            c = _np.linalg.solve(G, b)
        except Exception:
            c = _np.linalg.lstsq(G, b, rcond=None)[0]
        c = c.tolist()
    else:
        G = [[sum(r[i] * r[j] for r in X) for j in range(n)] for i in range(n)]
        b = [sum(r[i] * t for r, t in zip(X, y)) for i in range(n)]
        tr = sum(G[i][i] for i in range(n)) or 1.0
        for i in range(n):
            G[i][i] += 1e-6 * tr
        c = _gauss(G, b)

    escala = 1 << q
    return [max(-32768, min(32767, int(round(v * escala)))) for v in c]


def _gauss(G: List[List[float]], b: List[float]) -> List[float]:
    """Eliminacao de Gauss com pivot parcial (n pequeno)."""
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(G)]
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(M[r][i]))
        if abs(M[p][i]) < 1e-12:
            continue
        M[i], M[p] = M[p], M[i]
        piv = M[i][i]
        for r in range(i + 1, n):
            f = M[r][i] / piv
            if f:
                for col in range(i, n + 1):
                    M[r][col] -= f * M[i][col]
    c = [0.0] * n
    for i in range(n - 1, -1, -1):
        if abs(M[i][i]) < 1e-12:
            continue
        c[i] = (M[i][n] - sum(M[i][j] * c[j] for j in range(i + 1, n))) / M[i][i]
    return c


class WienerModel(BaseModel):
    """Geometria + taps + coeficientes quantizados."""

    __slots__ = ("length", "width", "height", "q", "taps", "coefs")

    def __init__(self, length: int, width: int, q: int,
                 taps: Sequence[Tuple[int, int]], coefs: Sequence[int]) -> None:
        self.length = length
        self.width, self.height = geometry(length, width)
        self.q = q
        self.taps = list(taps)
        self.coefs = list(coefs)

    @classmethod
    def from_data(cls, data: bytes, width: int | None = None, q: int = Q_DEFAULT,
                  taps: Sequence[Tuple[int, int]] | None = None,
                  period: int | str | None = None, **params) -> "WienerModel":
        w, h = geometry(len(data), width or 0)
        if taps is None:
            taps = list(TAPS_PADRAO)
            p = periodo_dominante(data, w, h) if period == "auto" else (period or 0)
            if p and p < h and p < w and (0, -p) not in taps:
                taps += [(0, -p), (-p, 0), (-p, -p)]
        taps = [(int(dy), int(dx)) for dy, dx in taps]
        coefs = _ajusta(data, w, h, taps, q) if len(data) else [0] * len(taps)
        return cls(len(data), w, q, taps, coefs)

    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["WienerModel", int]:
        length, offset = get_uint(data, offset)
        width, offset = get_uint(data, offset)
        q = data[offset]
        offset += 1
        n, offset = get_uint(data, offset)
        taps: List[Tuple[int, int]] = []
        coefs: List[int] = []
        for _ in range(n):
            dy, offset = get_int(data, offset)
            dx, offset = get_int(data, offset)
            c, offset = get_int(data, offset)
            taps.append((dy, dx))
            coefs.append(c)
        return cls(length, width, q, taps, coefs), offset

    def to_bytes(self) -> bytes:
        out = bytearray(put_uint(self.length))
        out += put_uint(self.width)
        out.append(self.q)
        out += put_uint(len(self.taps))
        for (dy, dx), c in zip(self.taps, self.coefs):
            out += put_int(dy) + put_int(dx) + put_int(c)
        return bytes(out)

    def limites(self) -> Tuple[int, int, int]:
        """(y0, x0, x1): zona onde todos os taps estao disponiveis."""
        y0 = -min(dy for dy, _ in self.taps)
        x0 = max(0, -min(dx for _, dx in self.taps))
        x1 = self.width - max(0, max(dx for _, dx in self.taps))
        return y0, x0, x1


class WienerCodec(BaseCodec):
    """Transformada preditiva: o payload tem o mesmo tamanho do input."""

    name = "wiener"
    codec_id = 14
    model_cls = WienerModel

    def __init__(self, width: int | None = None, q: int = Q_DEFAULT,
                 taps: Sequence[Tuple[int, int]] | None = None,
                 period: int | str | None = None, **params) -> None:
        super().__init__(width=width, q=q, taps=taps, period=period, **params)

    def _run(self, model: WienerModel, data: bytes, decoding: bool) -> bytes:
        img = ImageView(model.width, model.height, model.length,
                        None if decoding else data)
        width, length, q = model.width, model.length, model.q
        meio = 1 << (q - 1) if q else 0
        taps = model.taps
        coefs = model.coefs
        desloc = [dy * width + dx for dy, dx in taps]
        y0, x0, x1 = model.limites()
        out = bytearray(length)

        for y in range(model.height):
            base = y * width
            for x in range(width):
                idx = base + x
                if idx >= length:
                    break
                if y >= y0 and x0 <= x < x1:
                    acc = 0
                    for c, d in zip(coefs, desloc):
                        acc += c * img[idx + d]
                    pred = (acc + meio) >> q
                else:
                    a, b, c_, _d = img.neighbours(x, y)
                    pred = med(a, b, c_)
                if pred < 0:
                    pred = 0
                elif pred > 255:
                    pred = 255
                if decoding:
                    img[idx] = (data[idx] + pred) & 0xFF
                else:
                    out[idx] = (img[idx] - pred) & 0xFF

        return img.tobytes() if decoding else bytes(out)

    def encode_payload(self, data: bytes, model: WienerModel) -> bytes:
        return self._run(model, data, decoding=False)

    def decode_payload(self, payload: bytes, model: WienerModel) -> bytes:
        return self._run(model, payload, decoding=True)
