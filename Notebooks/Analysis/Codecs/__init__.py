"""
losslesscodecs -- modulo de codecs de compressao sem perdas.

Todos os codecs partilham a mesma interface (ver `base.py`):

    >>> from losslesscodecs import get_codec
    >>> codec = get_codec("huffman")
    >>> stream = codec.encode(b"abracadabra")   # bytes -> bytes (tudo incluido)
    >>> codec.decode(stream)
    b'abracadabra'

e o mesmo objecto/modelo em quatro passos:

    >>> model  = codec.build_model(b"abracadabra")   # dados   -> objecto
    >>> blob   = model.to_bytes()                    # objecto -> bytes
    >>> model2, off = type(model).parse(blob)        # bytes   -> objecto

Codecs disponiveis
------------------
Entropicos         : huffman, ans
Dicionario         : lz78, lzw, lzma
Transformadas      : mtf
Preditivos (imagem): png, locoi, calic, jpegls

Os codecs de imagem aceitam `width` (numero de colunas); sem ele os dados
sao tratados como uma unica linha.
"""

from __future__ import annotations

from typing import Dict, Type

from .base import BaseCodec, BaseModel, MAGIC, VERSION, get_uint, put_uint
from .ans import ANSCodec, ANSModel, ASNCodec
from .calic import CALICCodec, CALICModel
from .huffman import HuffmanCodec, HuffmanModel
from .jpeg_ls import JPEGLSCodec, JPEGLSModel
from .loco_i import LOCOICodec, LOCOIModel
from .lz78 import LZ78Codec, LZ78Model
from .lzma_codec import LZMACodec, LZMAModel
from .lzw import LZWCodec, LZWModel
from .mtf import MTFCodec, MTFModel
from .png_filters import PNGFilterCodec, PNGFilterModel
from .rle import RLECodec, RLEModel
from .template import TemplateCodec, TemplateModel
from .rice import RiceCodec, RiceModel
from .wiener import WienerCodec, WienerModel
from .edp import EDPCodec, EDPModel
from .ls6 import LS6Codec, LS6Model
from .auto import AutoCodec, AutoModel
from .ruido import RuidoCodec, RuidoModel
from .bellai import BellAI
from .predictors import PredictorCodec, PredictorModel



__all__ = [
    "BaseCodec", "BaseModel", "MAGIC", "VERSION",
    "HuffmanCodec", "HuffmanModel",
    "ANSCodec", "ANSModel", "ASNCodec",
    "LZ78Codec", "LZ78Model",
    "LZWCodec", "LZWModel",
    "MTFCodec", "MTFModel",
    "LZMACodec", "LZMAModel",
    "PNGFilterCodec", "PNGFilterModel",
    "LOCOICodec", "LOCOIModel",
    "JPEGLSCodec", "JPEGLSModel",
    "CALICCodec", "CALICModel",
    "RLECodec", "RLEModel",
    "RiceCodec", "RiceModel",
    "WienerCodec", "WienerModel",
    "TemplateCodec", "TemplateModel",
    "CODECS", "get_codec", "encode", "decode"
]

CODECS: Dict[str, Type[BaseCodec]] = {
    "huffman": HuffmanCodec,
    "ans": ANSCodec,
    "lz78": LZ78Codec,
    "lzw": LZWCodec,
    "auto": AutoCodec,
    "mtf": MTFCodec,
    "lzma": LZMACodec,
    "png": PNGFilterCodec,
    "locoi": LOCOICodec,
    "loco-i": LOCOICodec,
    "jpegls": JPEGLSCodec,
    "jpeg-ls": JPEGLSCodec,
    "calic": CALICCodec,
    "template": TemplateCodec,
    "rle": RLECodec,
    "rice": RiceCodec,
    "predictor": PredictorCodec,
    "wiener": WienerCodec,
    "ruido": RuidoCodec,
    "edp": EDPCodec, ## inviavel, muito lento mesmo muito lento
    "ls6": LS6Codec,
}

_BY_ID: Dict[int, Type[BaseCodec]] = {
    cls.codec_id: cls for cls in CODECS.values()
}


def get_codec(name: str, **params) -> BaseCodec:
    """Instancia um codec pelo nome (ver `CODECS`)."""
    try:
        cls = CODECS[name.lower()]
    except KeyError:
        raise KeyError(f"codec desconhecido: {name!r} (ver losslesscodecs.CODECS)") from None
    return cls(**params)


def encode(name: str, data: bytes, **params) -> bytes:
    """Atalho: comprime `data` com o codec `name`."""
    return get_codec(name, **params).encode(data)


def decode(stream: bytes) -> bytes:
    """Descomprime detectando o codec pelo cabecalho da propria stream."""
    if stream[:2] != MAGIC:
        raise ValueError("stream invalida: MAGIC em falta")
    cls = _BY_ID.get(stream[2])
    if cls is None:
        raise ValueError(f"id de codec desconhecido: {stream[2]}")
    return cls().decode(stream)
