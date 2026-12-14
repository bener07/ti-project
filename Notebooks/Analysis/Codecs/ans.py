"""
ANS -- Asymmetric Numeral Systems (variante rANS estatica, 8 bits).

Codificador entropico moderno: atinge praticamente a entropia (ao contrario
de Huffman, que esta limitado a um numero inteiro de bits por simbolo) com
velocidade comparavel.

Modelo: frequencias normalizadas para somarem 2^SCALE_BITS.

Formato do modelo:
    uint  n_simbolos_originais
    uint  n_simbolos_distintos
    para cada simbolo: byte simbolo + uint frequencia normalizada

Payload: estado final em 4 bytes (big-endian) seguido dos bytes de
renormalizacao -- o codificador produz os bytes em ordem inversa e o bloco
e invertido no fim, por isso o descodificador le tudo para a frente.
"""

from __future__ import annotations

from collections import Counter
from typing import Dict, List, Tuple

from .base import BaseCodec, BaseModel, get_uint, put_uint

SCALE_BITS = 12
SCALE = 1 << SCALE_BITS
RANS_L = 1 << 23          # limite inferior do estado
STATE_BYTES = 4


def _normalize(counts: Dict[int, int], total_target: int = SCALE) -> Dict[int, int]:
    """Normaliza as contagens para somarem `total_target`, sem zeros."""
    used = sorted(s for s, c in counts.items() if c)
    if not used:
        return {}
    if len(used) == 1:
        return {used[0]: total_target}
    total = sum(counts[s] for s in used)
    freqs = {s: max(1, counts[s] * total_target // total) for s in used}
    diff = total_target - sum(freqs.values())
    order = sorted(used, key=lambda s: (-freqs[s], s))
    i = 0
    while diff:
        s = order[i % len(order)]
        if diff > 0:
            freqs[s] += 1
            diff -= 1
        elif freqs[s] > 1:
            freqs[s] -= 1
            diff += 1
        i += 1
    return freqs


class ANSModel(BaseModel):
    """Distribuicao normalizada + numero de simbolos."""

    __slots__ = ("freqs", "length")

    def __init__(self, freqs: Dict[int, int], length: int) -> None:
        self.freqs = dict(freqs)
        self.length = length

    # -- construcao -------------------------------------------------------
    @classmethod
    def from_data(cls, data: bytes, **params) -> "ANSModel":
        return cls(_normalize(Counter(data)), len(data))

    @classmethod
    def from_frequencies(cls, frequencies: Dict[int, int]) -> "ANSModel":
        return cls(_normalize(dict(frequencies)), sum(frequencies.values()))

    # -- parsing / serializacao -------------------------------------------
    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["ANSModel", int]:
        length, offset = get_uint(data, offset)
        nsym, offset = get_uint(data, offset)
        freqs: Dict[int, int] = {}
        for _ in range(nsym):
            symbol = data[offset]
            offset += 1
            freq, offset = get_uint(data, offset)
            freqs[symbol] = freq
        return cls(freqs, length), offset

    def to_bytes(self) -> bytes:
        out = bytearray(put_uint(self.length))
        out += put_uint(len(self.freqs))
        for symbol in sorted(self.freqs):
            out.append(symbol)
            out += put_uint(self.freqs[symbol])
        return bytes(out)

    # -- derivados ---------------------------------------------------------
    def tables(self) -> Tuple[List[int], List[int], List[int]]:
        """(freq[256], cum[256], slot->simbolo)."""
        freq = [0] * 256
        cum = [0] * 256
        slot = [0] * SCALE
        acc = 0
        for symbol in sorted(self.freqs):
            f = self.freqs[symbol]
            freq[symbol] = f
            cum[symbol] = acc
            for i in range(acc, acc + f):
                slot[i] = symbol
            acc += f
        if self.freqs and acc != SCALE:
            raise ValueError(f"frequencias normalizadas invalidas (soma={acc})")
        return freq, cum, slot


class ANSCodec(BaseCodec):
    name = "ans"
    codec_id = 2
    model_cls = ANSModel

    def encode_payload(self, data: bytes, model: ANSModel) -> bytes:
        if not data:
            return b""
        freq, cum, _ = model.tables()
        out = bytearray()
        x = RANS_L
        for symbol in reversed(data):          # rANS codifica ao contrario
            f = freq[symbol]
            x_max = ((RANS_L >> SCALE_BITS) << 8) * f
            while x >= x_max:
                out.append(x & 0xFF)
                x >>= 8
            x = ((x // f) << SCALE_BITS) + (x % f) + cum[symbol]
        for _ in range(STATE_BYTES):           # flush do estado
            out.append(x & 0xFF)
            x >>= 8
        out.reverse()
        return bytes(out)

    def decode_payload(self, payload: bytes, model: ANSModel) -> bytes:
        if not model.length:
            return b""
        freq, cum, slot = model.tables()
        x = int.from_bytes(payload[:STATE_BYTES], "big")
        pos = STATE_BYTES
        mask = SCALE - 1
        out = bytearray()
        for _ in range(model.length):
            s = slot[x & mask]
            f = freq[s]
            x = f * (x >> SCALE_BITS) + (x & mask) - cum[s]
            while x < RANS_L:
                x = (x << 8) | payload[pos]
                pos += 1
            out.append(s)
        return bytes(out)


# alias defensivo: o enunciado escreve "ASN"
ASNCodec = ANSCodec
