"""
LZ78 -- dicionario explicito de frases.

Cada token e um par (indice_prefixo, novo_byte). O indice 0 e a raiz
(frase vazia). O dicionario e reconstruido implicitamente pelo
descodificador, por isso nao viaja na stream: so o *numero* de tokens.

O numero de bits do indice cresce com o dicionario: no token i (0-based)
existem i entradas + raiz, logo sao precisos max(1, i.bit_length()) bits.

Formato do modelo:
    uint  n_simbolos_originais
    uint  n_tokens
    byte  flag: 1 se o ultimo token nao tem byte novo
Payload: para cada token, indice (bits variaveis) + byte (8 bits).
"""

from __future__ import annotations

from typing import List, Tuple

from .base import BaseCodec, BaseModel, get_uint, put_uint
from .bitio import BitReader, BitWriter


def _index_bits(i: int) -> int:
    """Bits necessarios para o indice do token i (valores 0..i)."""
    return max(1, i.bit_length())


class LZ78Model(BaseModel):
    """Geometria do fluxo de tokens (o dicionario e implicito)."""

    __slots__ = ("length", "n_tokens", "open_tail")

    def __init__(self, length: int, n_tokens: int, open_tail: bool) -> None:
        self.length = length
        self.n_tokens = n_tokens
        self.open_tail = open_tail      # ultimo token sem byte novo

    @classmethod
    def from_data(cls, data: bytes, **params) -> "LZ78Model":
        tokens, open_tail = tokenize(data)
        return cls(len(data), len(tokens), open_tail)

    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["LZ78Model", int]:
        length, offset = get_uint(data, offset)
        n_tokens, offset = get_uint(data, offset)
        open_tail = bool(data[offset])
        return cls(length, n_tokens, open_tail), offset + 1

    def to_bytes(self) -> bytes:
        return put_uint(self.length) + put_uint(self.n_tokens) + bytes([int(self.open_tail)])


def tokenize(data: bytes) -> Tuple[List[Tuple[int, int | None]], bool]:
    """bytes -> lista de tokens (indice, byte|None)."""
    dictionary: dict[Tuple[int, int], int] = {}
    tokens: List[Tuple[int, int | None]] = []
    nxt = 1
    cur = 0
    for byte in data:
        key = (cur, byte)
        found = dictionary.get(key)
        if found is not None:
            cur = found
        else:
            tokens.append((cur, byte))
            dictionary[key] = nxt
            nxt += 1
            cur = 0
    open_tail = cur != 0
    if open_tail:
        tokens.append((cur, None))
    return tokens, open_tail


class LZ78Codec(BaseCodec):
    name = "lz78"
    codec_id = 3
    model_cls = LZ78Model

    def encode_payload(self, data: bytes, model: LZ78Model) -> bytes:
        tokens, _ = tokenize(data)
        bw = BitWriter()
        for i, (index, byte) in enumerate(tokens):
            bw.write_bits(index, _index_bits(i))
            if byte is not None:
                bw.write_bits(byte, 8)
        return bw.getvalue()

    def decode_payload(self, payload: bytes, model: LZ78Model) -> bytes:
        br = BitReader(payload)
        phrases: List[bytes] = [b""]
        out = bytearray()
        for i in range(model.n_tokens):
            index = br.read_bits(_index_bits(i))
            last = (i == model.n_tokens - 1) and model.open_tail
            if last:
                phrase = phrases[index]
                out += phrase
            else:
                phrase = phrases[index] + bytes([br.read_bits(8)])
                out += phrase
                phrases.append(phrase)
        return bytes(out[:model.length])
