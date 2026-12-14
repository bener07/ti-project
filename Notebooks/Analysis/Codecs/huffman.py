"""
Huffman estatico (versao simplificada do HuffmanCodec classico).

Diferencas em relacao a implementacao original do enunciado:
  * nao ha simbolo _EOF: o numero de simbolos vai no cabecalho;
  * codigos canonicos -- basta guardar o *comprimento* de cada codigo,
    o que torna o overhead da arvore pequeno e o parsing trivial;
  * o alfabeto e sempre 0..255 (stream de bytes).

Formato do modelo:
    uint  n_simbolos_originais
    uint  n_simbolos_distintos
    para cada simbolo (ordem crescente): byte simbolo + uint comprimento
"""

from __future__ import annotations

from collections import Counter
from heapq import heapify, heappop, heappush
from typing import Dict, List, Tuple

from .base import BaseCodec, BaseModel, get_uint, put_uint
from .bitio import BitReader, BitWriter


def _code_lengths(counts: Dict[int, int]) -> Dict[int, int]:
    """Comprimentos de Huffman (algoritmo classico com heap)."""
    if not counts:
        return {}
    if len(counts) == 1:
        return {next(iter(counts)): 1}

    heap = [(f, i, [s]) for i, (s, f) in enumerate(sorted(counts.items()))]
    heapify(heap)
    lengths = {s: 0 for s in counts}
    tie = len(heap)
    while len(heap) > 1:
        f1, _, s1 = heappop(heap)
        f2, _, s2 = heappop(heap)
        merged = s1 + s2
        for s in merged:
            lengths[s] += 1
        heappush(heap, (f1 + f2, tie, merged))
        tie += 1
    return lengths


def _canonical(lengths: Dict[int, int]) -> Dict[int, Tuple[int, int]]:
    """Comprimentos -> tabela {simbolo: (n_bits, valor)} (codigo canonico)."""
    items = sorted((l, s) for s, l in lengths.items() if l > 0)
    table: Dict[int, Tuple[int, int]] = {}
    code = 0
    prev = items[0][0] if items else 0
    for i, (length, symbol) in enumerate(items):
        if i:
            code += 1
            code <<= (length - prev)
            prev = length
        table[symbol] = (length, code)
    return table


class HuffmanModel(BaseModel):
    """Tabela de codigos (o "overhead da arvore")."""

    __slots__ = ("lengths", "length")

    def __init__(self, lengths: Dict[int, int], length: int) -> None:
        self.lengths = dict(lengths)
        self.length = length

    # -- construcao -------------------------------------------------------
    @classmethod
    def from_data(cls, data: bytes, **params) -> "HuffmanModel":
        return cls(_code_lengths(Counter(data)), len(data))

    @classmethod
    def from_frequencies(cls, frequencies: Dict[int, int]) -> "HuffmanModel":
        return cls(_code_lengths(dict(frequencies)), sum(frequencies.values()))

    # -- parsing / serializacao -------------------------------------------
    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["HuffmanModel", int]:
        length, offset = get_uint(data, offset)
        nsym, offset = get_uint(data, offset)
        lengths: Dict[int, int] = {}
        for _ in range(nsym):
            symbol = data[offset]
            offset += 1
            bits, offset = get_uint(data, offset)
            lengths[symbol] = bits
        return cls(lengths, length), offset

    def to_bytes(self) -> bytes:
        out = bytearray(put_uint(self.length))
        out += put_uint(len(self.lengths))
        for symbol in sorted(self.lengths):
            out.append(symbol)
            out += put_uint(self.lengths[symbol])
        return bytes(out)

    # -- derivados ---------------------------------------------------------
    def code_table(self) -> Dict[int, Tuple[int, int]]:
        return _canonical(self.lengths)

    def code_len(self) -> Tuple[List[int], List[int]]:
        """(simbolos, comprimentos) ordenados -- util para analise."""
        symbols = sorted(self.lengths)
        return symbols, [self.lengths[s] for s in symbols]


class HuffmanCodec(BaseCodec):
    name = "huffman"
    codec_id = 1
    model_cls = HuffmanModel

    def encode_payload(self, data: bytes, model: HuffmanModel) -> bytes:
        table = model.code_table()
        bw = BitWriter()
        for symbol in data:
            bits, value = table[symbol]
            bw.write_bits(value, bits)
        return bw.getvalue()

    def decode_payload(self, payload: bytes, model: HuffmanModel) -> bytes:
        lookup = {(b, v): s for s, (b, v) in model.code_table().items()}
        br = BitReader(payload)
        out = bytearray()
        size = 0
        code = 0
        while len(out) < model.length:
            code = (code << 1) | br.read_bit()
            size += 1
            symbol = lookup.get((size, code))
            if symbol is not None:
                out.append(symbol)
                size = 0
                code = 0
            elif size > 64:
                raise ValueError("codigo de Huffman invalido")
        return bytes(out)
