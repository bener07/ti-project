"""
LS6 -- preditor linear de 6 taps com intercepto, ajustado por minimos
quadrados a imagem inteira.

    pred = c0 + c1*W + c2*N + c3*NW + c4*NE + c5*WW + c6*NN

E a versao em codec do `Image.residuo_ls()`: a mesma vizinhanca de 6 taps
(W, N, NW, NE, WW, NN) e o mesmo intercepto. Diferenca para o `wiener`:
este tem WW e NN, que alcancam dois pixeis, e tem termo constante.

Foi o melhor preditor medido no conjunto Brodatz: 5.713 bps com `lzma` por
cima, contra 5.767 do `wiener` e 5.845 do `calic+ans`.

Os 7 coeficientes sao quantizados em virgula fixa (Q bits) e vao no
cabecalho -- ~16 bytes, ou 0.0005 bps numa pagina de 512x512.

Nas margens (y < 2, x < 2 ou x = W-1, onde WW/NN/NE nao existem) usa-se o
MED, exactamente como no `wiener`. O teste e identico nos dois sentidos.

Formato do modelo:
    uint  n_simbolos_originais
    uint  width
    byte  Q
    int   c0 (intercepto, em virgula fixa)
    int   c1..c6 (zig-zag + LEB128)
"""

from __future__ import annotations

from typing import List, Tuple

try:
    import numpy as _np
except ImportError:
    _np = None

from .base import BaseCodec, BaseModel, get_int, get_uint, put_int, put_uint
from ._image import ImageView, geometry, med
from .wiener import _gauss

Q_DEFAULT = 12
TAPS: List[Tuple[int, int]] = [(0, -1), (-1, 0), (-1, -1), (-1, 1), (0, -2), (-2, 0)]
NOMES_TAPS = ["W", "N", "NW", "NE", "WW", "NN"]
Y0, X0, X1_OFF = 2, 2, 1          # zona onde todos os taps existem


def _matrizes(im):
    """(alvo, colunas dos 6 taps) sobre a zona interior. Precisa de numpy."""
    X = im[Y0:, X0:im.shape[1] - X1_OFF]
    cols = [im[Y0 + dy:im.shape[0] + dy, X0 + dx:im.shape[1] - X1_OFF + dx]
            for dy, dx in TAPS]
    return X, cols


def _ajusta(data: bytes, width: int, height: int, q: int) -> List[int]:
    """Minimos quadrados -> [c0, c1..c6] em virgula fixa."""
    n = len(TAPS) + 1
    if height <= Y0 or width <= X0 + X1_OFF:
        return [0] * n
    if _np is not None:
        bruto = data[:width * height]
        if len(bruto) < width * height:
            bruto = bytes(bruto) + bytes(width * height - len(bruto))
        im = _np.frombuffer(bruto, dtype=_np.uint8).reshape(height, width).astype(_np.float64)
        X, cols = _matrizes(im)
        Z = _np.column_stack([_np.ones(X.size)] + [c.ravel() for c in cols])
        y = X.ravel()
        G = Z.T @ Z
        b = Z.T @ y
        G = G + _np.eye(n) * (1e-6 * (G.trace() + 1.0))
        try:
            c = _np.linalg.solve(G, b).tolist()
        except Exception:
            c = _np.linalg.lstsq(G, b, rcond=None)[0].tolist()
    else:
        # sem numpy: ajusta numa subamostra (os coeficientes vao no header)
        linhas, alvo = [], []
        k = 0
        passo = max(1, (height - Y0) * (width - X0 - X1_OFF) // 20000)
        for yy in range(Y0, height):
            for xx in range(X0, width - X1_OFF):
                k += 1
                if k % passo:
                    continue
                linhas.append([1.0] + [float(data[(yy + dy) * width + xx + dx])
                                       for dy, dx in TAPS])
                alvo.append(float(data[yy * width + xx]))
        if not linhas:
            return [0] * n
        G = [[sum(r[i] * r[j] for r in linhas) for j in range(n)] for i in range(n)]
        b = [sum(r[i] * t for r, t in zip(linhas, alvo)) for i in range(n)]
        tr = sum(G[i][i] for i in range(n)) or 1.0
        for i in range(n):
            G[i][i] += 1e-6 * tr
        c = _gauss(G, b)
    escala = 1 << q
    return [max(-(1 << 30), min((1 << 30) - 1, int(round(v * escala)))) for v in c]


class LS6Model(BaseModel):
    """Geometria + os 7 coeficientes quantizados."""

    __slots__ = ("length", "width", "height", "q", "coefs")

    def __init__(self, length: int, width: int, q: int, coefs) -> None:
        self.length = length
        self.width, self.height = geometry(length, width)
        self.q = q
        self.coefs = list(coefs)          # [c0, c1..c6]

    @classmethod
    def from_data(cls, data: bytes, width: int | None = None, q: int = Q_DEFAULT,
                  **params) -> "LS6Model":
        w, h = geometry(len(data), width or 0)
        coefs = _ajusta(data, w, h, q) if len(data) else [0] * (len(TAPS) + 1)
        return cls(len(data), w, q, coefs)

    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["LS6Model", int]:
        length, offset = get_uint(data, offset)
        width, offset = get_uint(data, offset)
        q = data[offset]
        offset += 1
        coefs = []
        for _ in range(len(TAPS) + 1):
            c, offset = get_int(data, offset)
            coefs.append(c)
        return cls(length, width, q, coefs), offset

    def to_bytes(self) -> bytes:
        out = bytearray(put_uint(self.length))
        out += put_uint(self.width)
        out.append(self.q)
        for c in self.coefs:
            out += put_int(c)
        return bytes(out)

    def coeficientes(self) -> dict:
        """Coeficientes em virgula flutuante, para inspeccao."""
        e = 1 << self.q
        return dict(zip(["c0"] + NOMES_TAPS, [c / e for c in self.coefs]))


class LS6Codec(BaseCodec):
    """Transformada preditiva: o payload tem o mesmo tamanho do input."""

    name = "ls6"
    codec_id = 18
    model_cls = LS6Model

    def __init__(self, width: int | None = None, q: int = Q_DEFAULT, **params) -> None:
        super().__init__(width=width, q=q, **params)

    # -- caminho numpy: so na codificacao ---------------------------------
    def encode_payload(self, data: bytes, model: LS6Model) -> bytes:
        if _np is None or not data:
            return self._lento(model, data, decoding=False)
        w, h, q = model.width, model.height, model.q
        bruto = data[:w * h]
        if len(bruto) < w * h:
            bruto = bytes(bruto) + bytes(w * h - len(bruto))
        im = _np.frombuffer(bruto, dtype=_np.uint8).reshape(h, w).astype(_np.int64)

        # MED em toda a imagem (regras de fronteira do pacote)
        A = _np.zeros_like(im); B = _np.zeros_like(im); C = _np.zeros_like(im)
        A[:, 1:] = im[:, :-1]; B[1:, :] = im[:-1, :]; C[1:, 1:] = im[:-1, :-1]
        A[1:, 0] = B[1:, 0]; C[1:, 0] = B[1:, 0]
        mn = _np.minimum(A, B); mx = _np.maximum(A, B)
        pred = _np.where(C >= mx, mn, _np.where(C <= mn, mx, A + B - C))

        if h > Y0 and w > X0 + X1_OFF:
            c = model.coefs
            acc = _np.full((h - Y0, w - X0 - X1_OFF), c[0], dtype=_np.int64)
            _X, cols = _matrizes(im)
            for ci, col in zip(c[1:], cols):
                acc += ci * col
            p = (acc + (1 << (q - 1) if q else 0)) >> q
            _np.clip(p, 0, 255, out=p)
            pred[Y0:, X0:w - X1_OFF] = p

        res = ((im - _np.clip(pred, 0, 255)) & 0xFF).astype(_np.uint8)
        return res.tobytes()[:model.length]

    def decode_payload(self, payload: bytes, model: LS6Model) -> bytes:
        return self._lento(model, payload, decoding=True)

    # -- ciclo sequencial: obrigatorio na descodificacao -------------------
    def _lento(self, model: LS6Model, data: bytes, decoding: bool) -> bytes:
        img = ImageView(model.width, model.height, model.length,
                        None if decoding else data)
        w, q, length = model.width, model.q, model.length
        meio = 1 << (q - 1) if q else 0
        c = model.coefs
        desloc = [dy * w + dx for dy, dx in TAPS]
        x1 = w - X1_OFF
        out = bytearray(length)
        for y in range(model.height):
            base = y * w
            for x in range(w):
                idx = base + x
                if idx >= length:
                    break
                if y >= Y0 and X0 <= x < x1:
                    acc = c[0]
                    for ci, d in zip(c[1:], desloc):
                        acc += ci * img[idx + d]
                    pred = (acc + meio) >> q
                else:
                    a, b, cc, _d = img.neighbours(x, y)
                    pred = med(a, b, cc)
                if pred < 0:
                    pred = 0
                elif pred > 255:
                    pred = 255
                if decoding:
                    img[idx] = (data[idx] + pred) & 0xFF
                else:
                    out[idx] = (img[idx] - pred) & 0xFF
        return img.tobytes() if decoding else bytes(out)
