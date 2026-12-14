"""
Utilitarios para os codecs preditivos de imagem (CALIC, LOCO-I, JPEG-LS).

Os dados sao interpretados como uma imagem de 8 bits, 1 componente, com
`width` colunas. A ultima linha pode estar incompleta (len(data) nao e
necessariamente multiplo de width).

Vizinhanca causal usada em toda a parte:

        c  b  d
        a  X

    a = W (esquerda), b = N (cima), c = NW, d = NE

Regras de fronteira (simplificadas mas deterministicas, iguais no
codificador e no descodificador):
    * primeira linha : b = c = d = 0 ; a = pixel a esquerda (0 se x == 0)
    * primeira coluna: a = c = b
    * ultima coluna  : d = b
"""

from __future__ import annotations

from typing import Tuple


def geometry(length: int, width: int | None = None) -> Tuple[int, int]:
    """Devolve (width, height) para `length` bytes.

    Sem `width` os dados sao tratados como uma unica linha.
    """
    if not width or width <= 0:
        width = length if length else 1
    height = (length + width - 1) // width if length else 0
    return width, height


class ImageView:
    """Buffer plano de width*height bytes com acesso a vizinhanca causal."""

    __slots__ = ("buf", "width", "height", "length")

    def __init__(self, width: int, height: int, length: int, data: bytes | None = None):
        self.width = width
        self.height = height
        self.length = length
        self.buf = bytearray(width * height)
        if data is not None:
            self.buf[:len(data)] = data

    # -- acesso -----------------------------------------------------------
    def px(self, x: int, y: int) -> int:
        """Pixel com coordenadas limitadas ao dominio causal disponivel."""
        if y < 0:
            return 0
        if x < 0:
            x = 0
        elif x >= self.width:
            x = self.width - 1
        return self.buf[y * self.width + x]

    def __getitem__(self, idx: int) -> int:
        return self.buf[idx]

    def __setitem__(self, idx: int, value: int) -> None:
        self.buf[idx] = value & 0xFF

    def neighbours(self, x: int, y: int) -> Tuple[int, int, int, int]:
        """(a, b, c, d) = (W, N, NW, NE) com as regras de fronteira acima."""
        if y == 0:
            a = self.buf[y * self.width + x - 1] if x > 0 else 0
            return a, 0, 0, 0
        row = y * self.width
        prev = row - self.width
        b = self.buf[prev + x]
        if x == 0:
            a = b
            c = b
        else:
            a = self.buf[row + x - 1]
            c = self.buf[prev + x - 1]
        d = self.buf[prev + x + 1] if x + 1 < self.width else b
        return a, b, c, d

    def extended(self, x: int, y: int, a: int) -> Tuple[int, int, int]:
        """(ww, nn, nne) para o preditor GAP do CALIC.

        `a` e o vizinho W (replicado quando x < 2, para nao sair da
        vizinhanca causal).
        """
        ww = self.buf[y * self.width + x - 2] if x >= 2 else a
        nn = self.px(x, y - 2)
        nne = self.px(x + 1, y - 2)
        return ww, nn, nne

    def tobytes(self) -> bytes:
        return bytes(self.buf[:self.length])


def med(a: int, b: int, c: int) -> int:
    """Preditor MED / LOCO-I (median edge detector)."""
    if c >= max(a, b):
        return min(a, b)
    if c <= min(a, b):
        return max(a, b)
    return a + b - c


def gap(a: int, b: int, c: int, d: int, ww: int, nn: int, nne: int) -> int:
    """Preditor GAP do CALIC (gradient adjusted prediction)."""
    dh = abs(a - ww) + abs(b - c) + abs(b - d)
    dv = abs(a - c) + abs(b - nn) + abs(d - nne)
    delta = dv - dh
    if delta > 80:              # aresta horizontal forte
        return a
    if delta < -80:             # aresta vertical forte
        return b
    pred = (a + b) // 2 + (d - c) // 4
    if delta > 32:
        pred = (pred + a) // 2
    elif delta > 8:
        pred = (3 * pred + a) // 4
    elif delta < -32:
        pred = (pred + b) // 2
    elif delta < -8:
        pred = (3 * pred + b) // 4
    return pred
