"""Metricas basicas para analisar as streams produzidas pelos codecs."""

from __future__ import annotations

from collections import Counter
from math import log2
from typing import Dict, Iterable, List

from . import CODECS, get_codec


def histogram(data: bytes) -> List[int]:
    """Ocorrencias de cada um dos 256 simbolos."""
    counts = Counter(data)
    return [counts.get(i, 0) for i in range(256)]


def entropy(data: bytes) -> float:
    """Entropia de ordem 0, em bits/simbolo."""
    n = len(data)
    if not n:
        return 0.0
    return -sum((c / n) * log2(c / n) for c in Counter(data).values())


def bits_per_symbol(original: bytes, encoded: bytes) -> float:
    """Bits efectivamente gastos por simbolo do ficheiro original."""
    return 8 * len(encoded) / len(original) if original else 0.0


def report(data: bytes, names: Iterable[str] | None = None, **params) -> Dict[str, dict]:
    """Compara varios codecs sobre os mesmos dados.

    Devolve {nome: {size, ratio, bps, entropy_out}}, onde `entropy_out` e a
    entropia da stream comprimida (util para ver quanta redundancia de
    ordem 0 ainda sobra, p.ex. depois de uma transformada preditiva).
    """
    if names is None:
        names = ["huffman", "ans", "lz78", "lzw", "mtf", "lzma",
                 "png", "locoi", "jpegls", "calic"]
    out: Dict[str, dict] = {}
    for name in names:
        codec = get_codec(name, **params) if params else get_codec(name)
        encoded = codec.encode(data)
        assert codec.decode(encoded) == data, f"{name}: roundtrip falhou"
        out[name] = {
            "size": len(encoded),
            "ratio": len(data) / len(encoded) if encoded else 0.0,
            "bps": bits_per_symbol(data, encoded),
            "entropy_out": entropy(encoded),
        }
    return out


def print_report(data: bytes, names: Iterable[str] | None = None, **params) -> None:
    """Imprime o resultado de `report` em tabela."""
    rows = report(data, names, **params)
    print(f"original: {len(data)} bytes, entropia = {entropy(data):.4f} bits/simbolo")
    print(f"{'codec':<10}{'bytes':>10}{'ratio':>8}{'bits/simb':>11}{'H(saida)':>10}")
    for name, m in rows.items():
        print(f"{name:<10}{m['size']:>10}{m['ratio']:>8.3f}"
              f"{m['bps']:>11.3f}{m['entropy_out']:>10.4f}")
