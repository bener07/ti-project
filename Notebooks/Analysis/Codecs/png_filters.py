"""
Filtros preditivos do PNG (RFC 2083, seccao 6).

    0 None     Raw(x)
    1 Sub      Raw(x) - Raw(x-bpp)
    2 Up       Raw(x) - Prior(x)
    3 Average  Raw(x) - floor((Raw(x-bpp) + Prior(x)) / 2)
    4 Paeth    Raw(x) - PaethPredictor(a, b, c)

Tudo em aritmetica modulo 256, logo a transformada e exactamente
reversivel. O tipo de filtro de cada linha vai no *modelo* (e nao em linha
como no PNG real) para que o payload seja apenas o fluxo de residuos --
que e o que interessa para a analise de entropia.

Por omissao cada linha usa o filtro que minimiza a soma dos valores
absolutos com sinal (a heuristica recomendada pelo PNG).

Formato do modelo:
    uint  n_simbolos_originais
    uint  width (bytes por linha)
    uint  bpp   (bytes por pixel)
    uint  n_linhas
    n_linhas bytes com o tipo de filtro
"""

from __future__ import annotations

from typing import List, Sequence, Tuple

from .base import BaseCodec, BaseModel, get_uint, put_uint

NONE, SUB, UP, AVERAGE, PAETH = range(5)
FILTER_NAMES = {NONE: "None", SUB: "Sub", UP: "Up", AVERAGE: "Average", PAETH: "Paeth"}


def paeth(a: int, b: int, c: int) -> int:
    """PaethPredictor(esquerda, cima, diagonal)."""
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _predict(ftype: int, row: Sequence[int], prior: Sequence[int], i: int, bpp: int) -> int:
    a = row[i - bpp] if i >= bpp else 0
    b = prior[i] if i < len(prior) else 0
    c = prior[i - bpp] if (i >= bpp and i - bpp < len(prior)) else 0
    if ftype == NONE:
        return 0
    if ftype == SUB:
        return a
    if ftype == UP:
        return b
    if ftype == AVERAGE:
        return (a + b) // 2
    if ftype == PAETH:
        return paeth(a, b, c)
    raise ValueError(f"tipo de filtro desconhecido: {ftype}")


def _filter_row(ftype: int, row: Sequence[int], prior: Sequence[int], bpp: int) -> bytearray:
    out = bytearray(len(row))
    for i in range(len(row)):
        out[i] = (row[i] - _predict(ftype, row, prior, i, bpp)) & 0xFF
    return out


def _unfilter_row(ftype: int, res: Sequence[int], prior: Sequence[int], bpp: int) -> bytearray:
    out = bytearray(len(res))
    for i in range(len(res)):
        out[i] = (res[i] + _predict(ftype, out, prior, i, bpp)) & 0xFF
    return out


def _cost(res: Sequence[int]) -> int:
    """Heuristica do PNG: soma dos residuos interpretados com sinal."""
    return sum(v if v < 128 else 256 - v for v in res)


class PNGFilterModel(BaseModel):
    """Geometria da imagem + filtro escolhido para cada linha."""

    __slots__ = ("length", "width", "bpp", "filters")

    def __init__(self, length: int, width: int, bpp: int, filters: Sequence[int]) -> None:
        self.length = length
        self.width = width
        self.bpp = bpp
        self.filters: List[int] = list(filters)

    @classmethod
    def from_data(cls, data: bytes, width: int | None = None, bpp: int = 1,
                  ftype: int | None = None, **params) -> "PNGFilterModel":
        length = len(data)
        if not width or width <= 0:
            width = length if length else 1
        nrows = (length + width - 1) // width if length else 0
        filters: List[int] = []
        prior: Sequence[int] = b""
        for r in range(nrows):
            row = data[r * width:(r + 1) * width]
            if ftype is None:
                best, best_cost = NONE, None
                for cand in (NONE, SUB, UP, AVERAGE, PAETH):
                    cost = _cost(_filter_row(cand, row, prior, bpp))
                    if best_cost is None or cost < best_cost:
                        best, best_cost = cand, cost
                filters.append(best)
            else:
                filters.append(ftype)
            prior = row
        return cls(length, width, bpp, filters)

    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["PNGFilterModel", int]:
        length, offset = get_uint(data, offset)
        width, offset = get_uint(data, offset)
        bpp, offset = get_uint(data, offset)
        nrows, offset = get_uint(data, offset)
        filters = list(data[offset:offset + nrows])
        return cls(length, width, bpp, filters), offset + nrows

    def to_bytes(self) -> bytes:
        return (put_uint(self.length) + put_uint(self.width) + put_uint(self.bpp)
                + put_uint(len(self.filters)) + bytes(self.filters))

    def filter_histogram(self) -> dict:
        return {FILTER_NAMES[f]: self.filters.count(f) for f in sorted(set(self.filters))}


class PNGFilterCodec(BaseCodec):
    """Transformada preditiva: o payload tem o mesmo tamanho do input."""

    name = "png"
    codec_id = 7
    model_cls = PNGFilterModel

    def __init__(self, width: int | None = None, bpp: int = 1, ftype: int | None = None,
                 **params) -> None:
        super().__init__(width=width, bpp=bpp, ftype=ftype, **params)

    def encode_payload(self, data: bytes, model: PNGFilterModel) -> bytes:
        out = bytearray()
        prior: Sequence[int] = b""
        for r, ftype in enumerate(model.filters):
            row = data[r * model.width:(r + 1) * model.width]
            out += _filter_row(ftype, row, prior, model.bpp)
            prior = row
        return bytes(out)

    def decode_payload(self, payload: bytes, model: PNGFilterModel) -> bytes:
        out = bytearray()
        prior: Sequence[int] = b""
        for r, ftype in enumerate(model.filters):
            res = payload[r * model.width:(r + 1) * model.width]
            row = _unfilter_row(ftype, res, prior, model.bpp)
            out += row
            prior = row
        return bytes(out[:model.length])
