"""
LZW -- Lempel-Ziv-Welch com codigos de largura variavel.

O dicionario comeca com os 256 bytes (codigos 0..255) e cresce a cada
token emitido. A largura do codigo i (1-based) e

    bits(i) = max(9, min(max_bits, (254 + i).bit_length()))

que depende *apenas* do indice do token, pelo que codificador e
descodificador estao sempre sincronizados (evita o classico "early change"
do LZW/GIF). Quando o dicionario atinge 2^max_bits deixa de crescer.

Formato do modelo:
    uint  n_simbolos_originais
    uint  n_codigos
    byte  max_bits
"""

from __future__ import annotations

from typing import List, Tuple

from .base import BaseCodec, BaseModel, get_uint, put_uint
from .bitio import BitReader, BitWriter

MAX_BITS_DEFAULT = 16


def _code_bits(i: int, max_bits: int) -> int:
    """Largura em bits do i-esimo codigo (i começa em 1)."""
    return max(9, min(max_bits, (254 + i).bit_length()))


def tokenize(data: bytes, max_bits: int = MAX_BITS_DEFAULT) -> List[int]:
    """bytes -> lista de codigos LZW."""
    limit = 1 << max_bits
    dictionary = {bytes([i]): i for i in range(256)}
    nxt = 256
    codes: List[int] = []
    w = b""
    for byte in data:
        wc = w + bytes([byte])
        if wc in dictionary:
            w = wc
        else:
            codes.append(dictionary[w])
            if nxt < limit:
                dictionary[wc] = nxt
                nxt += 1
            w = bytes([byte])
    if w:
        codes.append(dictionary[w])
    return codes


class LZWModel(BaseModel):
    """Geometria do fluxo de codigos (o dicionario e implicito)."""

    __slots__ = ("length", "n_codes", "max_bits")

    def __init__(self, length: int, n_codes: int, max_bits: int = MAX_BITS_DEFAULT) -> None:
        self.length = length
        self.n_codes = n_codes
        self.max_bits = max_bits

    @classmethod
    def from_data(cls, data: bytes, max_bits: int = MAX_BITS_DEFAULT, **params) -> "LZWModel":
        return cls(len(data), len(tokenize(data, max_bits)), max_bits)

    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["LZWModel", int]:
        length, offset = get_uint(data, offset)
        n_codes, offset = get_uint(data, offset)
        max_bits = data[offset]
        return cls(length, n_codes, max_bits), offset + 1

    def to_bytes(self) -> bytes:
        return put_uint(self.length) + put_uint(self.n_codes) + bytes([self.max_bits])


class LZWCodec(BaseCodec):
    name = "lzw"
    codec_id = 4
    model_cls = LZWModel

    def __init__(self, max_bits: int = MAX_BITS_DEFAULT, **params) -> None:
        super().__init__(max_bits=max_bits, **params)

    def encode_payload(self, data: bytes, model: LZWModel) -> bytes:
        codes = tokenize(data, model.max_bits)
        bw = BitWriter()
        for i, code in enumerate(codes, start=1):
            bw.write_bits(code, _code_bits(i, model.max_bits))
        return bw.getvalue()

    def decode_payload(self, payload: bytes, model: LZWModel) -> bytes:
        if not model.n_codes:
            return b""
        limit = 1 << model.max_bits
        br = BitReader(payload)
        phrases: List[bytes] = [bytes([i]) for i in range(256)]
        out = bytearray()

        code = br.read_bits(_code_bits(1, model.max_bits))
        prev = phrases[code]
        out += prev
        for i in range(2, model.n_codes + 1):
            code = br.read_bits(_code_bits(i, model.max_bits))
            if code < len(phrases):
                entry = phrases[code]
            elif code == len(phrases):
                entry = prev + prev[:1]      # caso KwKwK
            else:
                raise ValueError("codigo LZW invalido")
            out += entry
            if len(phrases) < limit:
                phrases.append(prev + entry[:1])
            prev = entry
        return bytes(out[:model.length])
