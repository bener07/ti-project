"""
Move-To-Front.

Transformada (nao compressora por si so): substitui cada byte pela sua
posicao actual numa lista que e reordenada colocando o simbolo usado na
frente. O output tem o mesmo tamanho do input mas concentra a
distribuicao em volta do zero -- e tipicamente ligado a jusante de uma
BWT e a montante de um codificador entropico (Huffman/ANS).

Formato do modelo:
    uint  n_simbolos
    byte  flag: 0 = alfabeto identidade 0..255, 1 = alfabeto explicito
    [256 bytes de alfabeto, se flag == 1]
"""

from __future__ import annotations

from typing import List, Sequence, Tuple

from .base import BaseCodec, BaseModel, get_uint, put_uint


class MTFModel(BaseModel):
    """Alfabeto inicial + numero de simbolos."""

    __slots__ = ("alphabet", "length")

    def __init__(self, alphabet: Sequence[int] | None, length: int) -> None:
        self.alphabet: List[int] = list(alphabet) if alphabet else list(range(256))
        self.length = length
        if sorted(self.alphabet) != list(range(256)):
            raise ValueError("o alfabeto tem de ser uma permutacao de 0..255")

    @classmethod
    def from_data(cls, data: bytes, alphabet: Sequence[int] | None = None, **params) -> "MTFModel":
        return cls(alphabet, len(data))

    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["MTFModel", int]:
        length, offset = get_uint(data, offset)
        explicit = data[offset]
        offset += 1
        if explicit:
            alphabet = list(data[offset:offset + 256])
            offset += 256
        else:
            alphabet = None
        return cls(alphabet, length), offset

    def to_bytes(self) -> bytes:
        identity = self.alphabet == list(range(256))
        out = bytearray(put_uint(self.length))
        out.append(0 if identity else 1)
        if not identity:
            out += bytes(self.alphabet)
        return bytes(out)


class MTFCodec(BaseCodec):
    name = "mtf"
    codec_id = 5
    model_cls = MTFModel

    def encode_payload(self, data: bytes, model: MTFModel) -> bytes:
        table = list(model.alphabet)
        out = bytearray()
        for byte in data:
            rank = table.index(byte)
            out.append(rank)
            if rank:
                table.pop(rank)
                table.insert(0, byte)
        return bytes(out)

    def decode_payload(self, payload: bytes, model: MTFModel) -> bytes:
        table = list(model.alphabet)
        out = bytearray()
        for rank in payload[:model.length]:
            byte = table[rank]
            out.append(byte)
            if rank:
                table.pop(rank)
                table.insert(0, byte)
        return bytes(out)
