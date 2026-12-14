"""
LOCO-I -- LOw COmplexity LOssless COmpression for Images (Weinberger et al.).

Aqui esta implementado o *andar de descorrelacao* do LOCO-I: o preditor MED
(median edge detector), com os residuos devolvidos modulo 256. O payload
tem exactamente o mesmo tamanho do input, o que o torna ideal para comparar
entropias antes/depois da predicao. A versao completa (modelacao de
contexto + Golomb-Rice) e o JPEG-LS, no modulo `jpeg_ls`.

    Px = MED(a, b, c) = min(a,b)   se c >= max(a,b)
                        max(a,b)   se c <= min(a,b)
                        a + b - c  caso contrario

Formato do modelo:
    uint  n_simbolos_originais
    uint  width
"""

from __future__ import annotations

from typing import Tuple

from .base import BaseCodec, BaseModel, get_uint, put_uint
from ._image import ImageView, geometry, med


class LOCOIModel(BaseModel):
    """Geometria da imagem."""

    __slots__ = ("length", "width", "height")

    def __init__(self, length: int, width: int) -> None:
        self.length = length
        self.width, self.height = geometry(length, width)

    @classmethod
    def from_data(cls, data: bytes, width: int | None = None, **params) -> "LOCOIModel":
        return cls(len(data), width or 0)

    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["LOCOIModel", int]:
        length, offset = get_uint(data, offset)
        width, offset = get_uint(data, offset)
        return cls(length, width), offset

    def to_bytes(self) -> bytes:
        return put_uint(self.length) + put_uint(self.width)


class LOCOICodec(BaseCodec):
    name = "locoi"
    codec_id = 8
    model_cls = LOCOIModel

    def __init__(self, width: int | None = None, **params) -> None:
        super().__init__(width=width, **params)

    def encode_payload(self, data: bytes, model: LOCOIModel) -> bytes:
        img = ImageView(model.width, model.height, model.length, data)
        width = model.width
        out = bytearray(model.length)
        for y in range(model.height):
            base = y * width
            for x in range(width):
                idx = base + x
                if idx >= model.length:
                    break
                a, b, c, _d = img.neighbours(x, y)
                out[idx] = (img[idx] - med(a, b, c)) & 0xFF
        return bytes(out)

    def decode_payload(self, payload: bytes, model: LOCOIModel) -> bytes:
        img = ImageView(model.width, model.height, model.length)
        width = model.width
        for y in range(model.height):
            base = y * width
            for x in range(width):
                idx = base + x
                if idx >= model.length:
                    break
                a, b, c, _d = img.neighbours(x, y)
                img[idx] = (payload[idx] + med(a, b, c)) & 0xFF
        return img.tobytes()
