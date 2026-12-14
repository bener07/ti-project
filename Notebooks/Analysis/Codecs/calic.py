"""
CALIC -- Context-based Adaptive Lossless Image Codec (Wu & Memon).

Implementado o modo continuo (o modo binario do CALIC original nao esta
incluido):

  1. preditor GAP (gradient adjusted prediction), que usa a vizinhanca
     alargada W, WW, N, NN, NW, NE, NNE para detectar a orientacao das
     arestas;
  2. cancelamento de bias dependente do contexto: o contexto e formado por
     8 niveis de energia do erro (delta = dh + dv + 2*|erro anterior|) e
     pelo padrao de textura de 6 vizinhos comparados com a predicao
     (64 padroes) -> 512 contextos. A media do erro em cada contexto e
     subtraida a predicao e actualizada *a posteriori*, o que mantem tudo
     causal e exactamente reproduzivel na descodificacao.

O payload sao os residuos modulo 256 (mesmo tamanho do input): o CALIC
original liga a jusante um codificador aritmetico -- aqui isso fica a cargo
de outro codec do pacote (ex.: ANS ou Huffman sobre este output).

Formato do modelo:
    uint  n_simbolos_originais
    uint  width
    byte  bias (0/1) -- cancelamento de bias activo
"""

from __future__ import annotations

from typing import Tuple

from .base import BaseCodec, BaseModel, get_uint, put_uint
from ._image import ImageView, gap, geometry

ENERGY_LEVELS = (5, 15, 25, 42, 60, 85, 140)   # fronteiras dos 8 niveis
N_CONTEXTS = 8 * 64


def _energy_level(delta: int) -> int:
    for i, bound in enumerate(ENERGY_LEVELS):
        if delta <= bound:
            return i
    return len(ENERGY_LEVELS)


def _texture(pred: int, a: int, b: int, c: int, d: int, nn: int, ww: int) -> int:
    """Padrao binario de 6 vizinhos relativamente a predicao."""
    return ((a < pred) | ((b < pred) << 1) | ((c < pred) << 2)
            | ((d < pred) << 3) | ((nn < pred) << 4) | ((ww < pred) << 5))


class CALICModel(BaseModel):
    """Geometria da imagem + opcoes do preditor."""

    __slots__ = ("length", "width", "height", "bias")

    def __init__(self, length: int, width: int, bias: bool = True) -> None:
        self.length = length
        self.width, self.height = geometry(length, width)
        self.bias = bias

    @classmethod
    def from_data(cls, data: bytes, width: int | None = None, bias: bool = True,
                  **params) -> "CALICModel":
        return cls(len(data), width or 0, bias)

    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["CALICModel", int]:
        length, offset = get_uint(data, offset)
        width, offset = get_uint(data, offset)
        bias = bool(data[offset])
        return cls(length, width, bias), offset + 1

    def to_bytes(self) -> bytes:
        return put_uint(self.length) + put_uint(self.width) + bytes([int(self.bias)])


class CALICCodec(BaseCodec):
    name = "calic"
    codec_id = 10
    model_cls = CALICModel

    def __init__(self, width: int | None = None, bias: bool = True, **params) -> None:
        super().__init__(width=width, bias=bias, **params)

    # -- nucleo partilhado pelos dois sentidos ----------------------------
    def _run(self, model: CALICModel, data: bytes, decoding: bool) -> bytes:
        img = ImageView(model.width, model.height, model.length,
                        None if decoding else data)
        width = model.width
        out = bytearray(model.length)
        err_sum = [0] * N_CONTEXTS
        err_cnt = [0] * N_CONTEXTS
        prev_err = 0

        for y in range(model.height):
            base = y * width
            for x in range(width):
                idx = base + x
                if idx >= model.length:
                    break
                a, b, c, d = img.neighbours(x, y)
                ww, nn, nne = img.extended(x, y, a)

                pred = gap(a, b, c, d, ww, nn, nne)
                ctx = 0
                if model.bias:
                    dh = abs(a - ww) + abs(b - c) + abs(b - d)
                    dv = abs(a - c) + abs(b - nn) + abs(d - nne)
                    ctx = (_energy_level(dh + dv + 2 * abs(prev_err)) * 64
                           + _texture(pred, a, b, c, d, nn, ww))
                    n = err_cnt[ctx]
                    if n:
                        pred += err_sum[ctx] // n
                pred = 0 if pred < 0 else (255 if pred > 255 else pred)

                if decoding:
                    value = (data[idx] + pred) & 0xFF
                    img[idx] = value
                else:
                    value = img[idx]
                    out[idx] = (value - pred) & 0xFF

                if model.bias:
                    error = value - pred
                    err_sum[ctx] += error
                    err_cnt[ctx] += 1
                    if err_cnt[ctx] >= 128:          # "esquecimento" periodico
                        err_sum[ctx] >>= 1
                        err_cnt[ctx] >>= 1
                    prev_err = error

        return img.tobytes() if decoding else bytes(out)

    def encode_payload(self, data: bytes, model: CALICModel) -> bytes:
        return self._run(model, data, decoding=False)

    def decode_payload(self, payload: bytes, model: CALICModel) -> bytes:
        return self._run(model, payload, decoding=True)
