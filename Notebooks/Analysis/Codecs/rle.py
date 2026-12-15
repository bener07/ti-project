"""
RLE -- Run-Length Encoding, esquema PackBits (o mesmo do TIFF/PICT).

Cada bloco comeca por um byte de controlo:

    0..127    copiar os proximos (n + 1) bytes literais   (1..128)
    129..255  repetir o proximo byte (257 - n) vezes      (2..128)
    128       nao usado (no-op)

Vantagem sobre o RLE ingenuo com byte de escape: nao ha simbolo
reservado, e o pior caso expande apenas 1 byte por cada 128 literais
(~0.8%), em vez de duplicar o ficheiro.

`min_run` controla a partir de que comprimento vale a pena codificar uma
corrida (3 por omissao; 2 ganha mais em imagens com muitos pares iguais,
mas expande mais nos dados sem corridas). So afecta a codificacao -- o
descodificador nao precisa de o saber, por isso nao vai no modelo.

Formato do modelo:
    uint  n_simbolos_originais
"""

from __future__ import annotations

from typing import Tuple

from .base import BaseCodec, BaseModel, get_uint, put_uint

MAX_RUN = 128
MAX_LITERAL = 128
MIN_RUN_DEFAULT = 3


class RLEModel(BaseModel):
    """Numero de simbolos originais (o resto esta nos bytes de controlo)."""

    __slots__ = ("length",)

    def __init__(self, length: int) -> None:
        self.length = length

    @classmethod
    def from_data(cls, data: bytes, **params) -> "RLEModel":
        return cls(len(data))

    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["RLEModel", int]:
        length, offset = get_uint(data, offset)
        return cls(length), offset

    def to_bytes(self) -> bytes:
        return put_uint(self.length)


class RLECodec(BaseCodec):
    name = "rle"
    codec_id = 11
    model_cls = RLEModel

    def __init__(self, min_run: int = MIN_RUN_DEFAULT, **params) -> None:
        if not 2 <= min_run <= MAX_RUN:
            raise ValueError("min_run tem de estar entre 2 e 128")
        super().__init__(min_run=min_run, **params)

    def encode_payload(self, data: bytes, model: RLEModel) -> bytes:
        min_run = self.params.get("min_run", MIN_RUN_DEFAULT)
        out = bytearray()
        i = 0
        n = len(data)
        while i < n:
            # corrida que comeca em i
            run = 1
            while i + run < n and data[i + run] == data[i] and run < MAX_RUN:
                run += 1
            if run >= min_run:
                out.append(257 - run)
                out.append(data[i])
                i += run
                continue

            # bloco de literais ate aparecer uma corrida que compense
            j = i
            lit = 0
            while j < n and lit < MAX_LITERAL:
                r = 1
                while j + r < n and data[j + r] == data[j] and r < min_run:
                    r += 1
                if r >= min_run:
                    break
                j += 1
                lit += 1
            out.append(lit - 1)
            out += data[i:i + lit]
            i = j
        return bytes(out)

    def decode_payload(self, payload: bytes, model: RLEModel) -> bytes:
        out = bytearray()
        i = 0
        end = len(payload)
        while i < end and len(out) < model.length:
            ctrl = payload[i]
            i += 1
            if ctrl < 128:                       # literais
                count = ctrl + 1
                out += payload[i:i + count]
                i += count
            elif ctrl > 128:                     # corrida
                count = 257 - ctrl
                out += bytes([payload[i]]) * count
                i += 1
        return bytes(out[:model.length])