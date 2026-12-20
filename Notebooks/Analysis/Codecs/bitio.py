"""Escrita/leitura de bits (MSB primeiro) e codigos de Golomb-Rice."""

from __future__ import annotations


class BitWriter:
    """Acumula bits e devolve bytes (o ultimo byte e preenchido com zeros)."""

    __slots__ = ("_out", "_buf", "_n")

    def __init__(self) -> None:
        self._out = bytearray()
        self._buf = 0
        self._n = 0

    def write_bit(self, bit: int) -> None:
        self._buf = (self._buf << 1) | (bit & 1)
        self._n += 1
        if self._n == 8:
            self._out.append(self._buf)
            self._buf = 0
            self._n = 0

    def write_bits(self, value: int, nbits: int) -> None:
        """Escreve `nbits` bits de `value`, MSB primeiro."""
        if nbits <= 0:
            return
        self._buf = (self._buf << nbits) | (value & ((1 << nbits) - 1))
        self._n += nbits
        if self._n >= 8:
            # despeja todos os bytes completos de uma so vez
            inteiros = self._n >> 3
            resto = self._n & 7
            self._out += ((self._buf >> resto)
                          & ((1 << (inteiros << 3)) - 1)).to_bytes(inteiros, "big")
            self._n = resto
            self._buf &= (1 << resto) - 1

    def write_bytes(self, data: bytes) -> None:
        """Escreve bytes inteiros (caminho rapido se ja estiver alinhado)."""
        if not data:
            return
        if self._n == 0:
            self._out += data
        else:
            # um unico inteiro grande em vez de um ciclo por byte
            self.write_bits(int.from_bytes(data, "big"), len(data) << 3)

    def write_unary(self, n: int) -> None:
        """`n` zeros seguidos de um 1."""
        self.write_bits(1, n + 1)

    @property
    def nbits(self) -> int:
        return len(self._out) * 8 + self._n

    def getvalue(self) -> bytes:
        if self._n:
            return bytes(self._out) + bytes([(self._buf << (8 - self._n)) & 0xFF])
        return bytes(self._out)


class BitReader:
    """Le bits de um bloco de bytes. Para alem do fim devolve zeros."""

    __slots__ = ("_data", "_pos", "_bit")

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._pos = 0
        self._bit = 0

    def read_bit(self) -> int:
        if self._pos >= len(self._data):
            return 0
        bit = (self._data[self._pos] >> (7 - self._bit)) & 1
        self._bit += 1
        if self._bit == 8:
            self._bit = 0
            self._pos += 1
        return bit

    def read_bits(self, nbits: int) -> int:
        """Le `nbits` bits, MSB primeiro. Para alem do fim devolve zeros."""
        if nbits <= 0:
            return 0
        value = 0
        lidos = 0
        n = len(self._data)
        while lidos < nbits:
            if self._pos >= n:
                return value << (nbits - lidos)
            sobra = 8 - self._bit
            leva = sobra if sobra < nbits - lidos else nbits - lidos
            pedaco = (self._data[self._pos] >> (sobra - leva)) & ((1 << leva) - 1)
            value = (value << leva) | pedaco
            lidos += leva
            self._bit += leva
            if self._bit == 8:
                self._bit = 0
                self._pos += 1
        return value

    def read_bytes(self, count: int) -> bytes:
        """Le `count` bytes inteiros (caminho rapido se ja estiver alinhado)."""
        if count <= 0:
            return b""
        if self._bit == 0:
            out = self._data[self._pos:self._pos + count]
            self._pos += count
            if len(out) < count:
                out = bytes(out) + bytes(count - len(out))
            return bytes(out)
        return self.read_bits(count << 3).to_bytes(count, "big")

    def read_unary(self, limit: int = 1 << 20) -> int:
        n = 0
        while self.read_bit() == 0:
            n += 1
            if n > limit:
                raise ValueError("codigo unario invalido (stream corrompida?)")
        return n


# ---------------------------------------------------------------------------
# Golomb-Rice com escape (conforme ITU-T T.87 / JPEG-LS)
# ---------------------------------------------------------------------------
def golomb_encode(bw: BitWriter, value: int, k: int, limit: int, qbpp: int) -> None:
    """Codifica `value` >= 0 com parametro de Rice `k` e escape em `limit`."""
    high = value >> k
    if high < limit - qbpp - 1:
        bw.write_unary(high)
        bw.write_bits(value & ((1 << k) - 1), k)
    else:
        bw.write_unary(limit - qbpp - 1)
        bw.write_bits(value - 1, qbpp)


def golomb_decode(br: BitReader, k: int, limit: int, qbpp: int) -> int:
    """Inverso de `golomb_encode`."""
    high = br.read_unary(limit + 32)
    if high < limit - qbpp - 1:
        return (high << k) | br.read_bits(k)
    return br.read_bits(qbpp) + 1