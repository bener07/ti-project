"""
rANS -- codificador por intervalos dados por simbolo (usado pelo bellAI).

Nao e um codec da lista CODECS: nao recebe bytes, recebe para cada simbolo o
intervalo [inicio, inicio + freq) que o seu valor ocupa numa escala de 0 a
2^SCALE_BITS (P = freq / 2^SCALE_BITS). E um modulo auxiliar, como o base.py.

K estados em paralelo ("faixas"), codificacao em numpy.

Cada simbolo i e codificado na faixa i mod K. As K faixas avancam juntas:
um passo numpy trata K simbolos de uma vez. Na descodificacao as faixas sao
lidas pela mesma ordem (i mod K), um simbolo de cada vez, porque a
distribuicao de cada pixel so se conhece depois do pixel anterior.

Estado de 64 bits por faixa (entre 2^31 e 2^63), saida em palavras de 32 bits
(no maximo uma palavra por simbolo). Probabilidades com soma 2^SCALE_BITS.

Formato:
    uint16   K (numero de faixas)
    K x 8 B  estados finais (big-endian)
    palavras de 32 bits (big-endian), pela ordem em que o descodificador as le

Uso:
    dados = codificar(inicio, freq, faixas=32)        # arrays numpy de inteiros
    d = DescodificadorRANS(dados)
    v = d.descodificar(cdf)                           # cdf(v): v = 0..256
"""

from __future__ import annotations

from typing import Callable

import numpy as np

SCALE_BITS = 16                  # probabilidades: inteiros com soma 2^16
RANS_L = 1 << 31                 # limite inferior do estado
WORD_BITS = 32                   # renormalizacao: sai/entra uma palavra de 32 bits
STATE_BYTES = 8
FAIXAS = 32


def codificar(inicio, freq, faixas: int = FAIXAS) -> bytes:
    """inicio, freq: um par por simbolo (o simbolo ocupa [inicio, inicio+freq)
    numa escala de 0 a 2^SCALE_BITS). Devolve os bytes."""
    c = np.asarray(inicio, np.uint64).ravel()
    f = np.asarray(freq, np.uint64).ravel()
    n = c.size
    K = max(1, min(faixas, n))
    passos = -(-n // K)
    x = np.full(K, RANS_L, np.uint64)
    blocos = []                                   # palavras emitidas, um bloco por passo
    for t in range(passos - 1, -1, -1):           # rANS codifica de tras para a frente
        a, b = t * K, min(t * K + K, n)
        m = b - a
        xs, fs, cs = x[:m], f[a:b], c[a:b]
        lim = (fs << np.uint64(WORD_BITS + 31 - SCALE_BITS))   # ((L >> SCALE) << WORD) * f
        sai = xs >= lim                            # faixas que precisam de renormalizar
        blocos.append((xs[sai] & np.uint64(0xFFFFFFFF)).astype(">u4"))
        xs[sai] >>= np.uint64(WORD_BITS)
        x[:m] = ((xs // fs) << np.uint64(SCALE_BITS)) + (xs % fs) + cs
    blocos.reverse()                              # o descodificador le do passo 0 em diante
    palavras = np.concatenate(blocos) if blocos else np.zeros(0, ">u4")
    return (int(K).to_bytes(2, "big") + x.astype(">u8").tobytes()
            + palavras.astype(">u4").tobytes())


class DescodificadorRANS:
    """Descodifica um simbolo de cada vez (faixa i mod K), com a cdf desse simbolo."""

    def __init__(self, dados: bytes) -> None:
        self.K = int.from_bytes(dados[:2], "big")
        p = 2 + STATE_BYTES * self.K
        self.x = [int(v) for v in np.frombuffer(dados[2:p], ">u8")]
        self.w = [int(v) for v in np.frombuffer(dados[p:], ">u4")]
        self.pos = 0
        self.i = 0
        self.mask = (1 << SCALE_BITS) - 1

    def descodificar(self, cdf: Callable[[int], int], n_valores: int = 256) -> int:
        """cdf(v): inteiro, cdf(0) = 0, cdf(n_valores) = 2^SCALE_BITS, crescente.
        Se cdf tiver o metodo palpite(alvo), usa-o para acelerar a procura."""
        j = self.i % self.K
        x = self.x[j]
        slot = x & self.mask
        lo, hi = 0, n_valores
        palpite = getattr(cdf, "palpite", None)
        if palpite is not None:
            g = palpite(slot)
            a, b = max(g - 2, 0), min(g + 3, n_valores)
            if cdf(a) <= slot and (b == n_valores or cdf(b) > slot):
                lo, hi = a, b
        while hi - lo > 1:
            mid = (lo + hi) >> 1
            if cdf(mid) <= slot:
                lo = mid
            else:
                hi = mid
        c0 = cdf(lo)
        x = (cdf(lo + 1) - c0) * (x >> SCALE_BITS) + slot - c0
        if x < RANS_L:
            x = (x << WORD_BITS) | self.w[self.pos]
            self.pos += 1
        self.x[j] = x
        self.i += 1
        return lo
