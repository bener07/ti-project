"""
LZMA -- via o modulo `lzma` da biblioteca padrao (liblzma).

Usa o formato RAW com um unico filtro LZMA2 e o preset guardado no modelo,
de forma a nao arrastar o cabecalho do contentor .xz (o nosso cabecalho ja
traz a informacao necessaria).

Formato do modelo:
    uint  n_simbolos_originais
    byte  preset (0..9)
"""

from __future__ import annotations

import lzma
from typing import Tuple

from .base import BaseCodec, BaseModel, get_uint, put_uint

PRESET_DEFAULT = 6


class LZMAModel(BaseModel):
    """Parametros do filtro LZMA2."""

    __slots__ = ("length", "preset")

    def __init__(self, length: int, preset: int = PRESET_DEFAULT) -> None:
        self.length = length
        self.preset = preset

    @classmethod
    def from_data(cls, data: bytes, preset: int = PRESET_DEFAULT, **params) -> "LZMAModel":
        return cls(len(data), preset)

    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["LZMAModel", int]:
        length, offset = get_uint(data, offset)
        preset = data[offset]
        return cls(length, preset), offset + 1

    def to_bytes(self) -> bytes:
        return put_uint(self.length) + bytes([self.preset])

    def filters(self):
        return [{"id": lzma.FILTER_LZMA2, "preset": self.preset}]


class LZMACodec(BaseCodec):
    name = "lzma"
    codec_id = 6
    model_cls = LZMAModel

    def __init__(self, preset: int = PRESET_DEFAULT, **params) -> None:
        super().__init__(preset=preset, **params)

    def encode_payload(self, data: bytes, model: LZMAModel) -> bytes:
        return lzma.compress(data, format=lzma.FORMAT_RAW, filters=model.filters())

    def decode_payload(self, payload: bytes, model: LZMAModel) -> bytes:
        if not model.length:
            return b""
        return lzma.decompress(payload, format=lzma.FORMAT_RAW, filters=model.filters())
