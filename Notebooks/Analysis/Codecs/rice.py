"""
Golomb-Rice puro sobre uma stream de bytes.

Pensado para ligar a seguir a um preditor:

    res = get_codec("locoi", width=W).encode_payload(raw, modelo)
    out = get_codec("rice").encode(res)

Cadeia de operacoes por simbolo:

    byte -> erro com sinal (v >= 128 -> v - 256, se signed)
         -> zig-zag        (2e se e >= 0, -2e-1 se e < 0)
         -> Golomb-Rice com parametro k e escape

Com `signed=False` os bytes sao tratados como magnitudes 0..255 e nao ha
zig-zag (fazer zig-zag a valores ja positivos passava de 255 e estourava o
escape de 8 bits).

Parametro k
-----------
Por omissao e adaptativo, com a regra do JPEG-LS: k e o menor inteiro tal
que (N << k) >= A, com A a somar |erro| e N a contar amostras; de RESET em
RESET ambos sao divididos por 2 (esquecimento). Nao custa bits nenhuns -- o
descodificador refaz a mesma conta.

Com `fixed_k=n` usa sempre o mesmo k (util para comparar no relatorio).

Escape
------
Sem limite, um unico outlier gasta centenas de bits em unario. O codigo
usa o escape do T.87: a partir de `limit - qbpp - 1` zeros, o valor vai em
`qbpp` bits literais.

Formato do modelo:
    uint  n_simbolos_originais
    byte  flags: bit 0 = signed
    byte  fixed_k (255 = adaptativo)
    byte  reset
"""

from __future__ import annotations

from typing import Tuple

from .base import BaseCodec, BaseModel, get_uint, put_uint
from .bitio import BitReader, BitWriter, golomb_decode, golomb_encode

RESET_DEFAULT = 64
QBPP = 8                      # alfabeto de 8 bits
LIMIT = 2 * (8 + 8)           # = 32, como no T.87 para 8 bits
ADAPTATIVO = 255


def zigzag(errval: int) -> int:
    """Erro com sinal -> inteiro >= 0 (0, -1, 1, -2, 2, ... -> 0, 1, 2, 3, 4)."""
    return 2 * errval if errval >= 0 else -2 * errval - 1


def unzigzag(mapped: int) -> int:
    """Inverso de `zigzag`."""
    return mapped // 2 if mapped % 2 == 0 else -((mapped + 1) // 2)


class RiceModel(BaseModel):
    """Parametros do codificador (as estatisticas sao refeitas na descodificacao)."""

    __slots__ = ("length", "signed", "fixed_k", "reset")

    def __init__(self, length: int, signed: bool = True,
                 fixed_k: int | None = None, reset: int = RESET_DEFAULT) -> None:
        self.length = length
        self.signed = signed
        self.fixed_k = fixed_k
        self.reset = reset

    @classmethod
    def from_data(cls, data: bytes, signed: bool = True, fixed_k: int | None = None,
                  reset: int = RESET_DEFAULT, **params) -> "RiceModel":
        return cls(len(data), signed, fixed_k, reset)

    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["RiceModel", int]:
        length, offset = get_uint(data, offset)
        flags = data[offset]
        k = data[offset + 1]
        reset = data[offset + 2]
        return cls(length, bool(flags & 1),
                   None if k == ADAPTATIVO else k, reset), offset + 3

    def to_bytes(self) -> bytes:
        return (put_uint(self.length)
                + bytes([1 if self.signed else 0,
                         ADAPTATIVO if self.fixed_k is None else self.fixed_k,
                         self.reset]))


class RiceCodec(BaseCodec):
    name = "rice"
    codec_id = 13
    model_cls = RiceModel

    def __init__(self, signed: bool = True, fixed_k: int | None = None,
                 reset: int = RESET_DEFAULT, **params) -> None:
        if fixed_k is not None and not 0 <= fixed_k < ADAPTATIVO:
            raise ValueError("fixed_k tem de estar entre 0 e 254")
        super().__init__(signed=signed, fixed_k=fixed_k, reset=reset, **params)

    @staticmethod
    def _k(n: int, a: int) -> int:
        k = 0
        while (n << k) < a:
            k += 1
        return k

    def encode_payload(self, data: bytes, model: RiceModel) -> bytes:
        bw = BitWriter()
        fixo = model.fixed_k
        reset = model.reset
        a, n = 4, 1                       # mesmos valores iniciais do T.87
        for byte in data:
            if model.signed:
                err = byte - 256 if byte >= 128 else byte
                m = zigzag(err)
            else:
                err = m = byte          # ja e >= 0: nao ha zig-zag a fazer
            k = fixo if fixo is not None else self._k(n, a)
            golomb_encode(bw, m, k, LIMIT, QBPP)
            if fixo is None:
                a += abs(err)
                n += 1
                if n == reset:
                    a >>= 1
                    n >>= 1
        return bw.getvalue()

    def decode_payload(self, payload: bytes, model: RiceModel) -> bytes:
        br = BitReader(payload)
        out = bytearray()
        fixo = model.fixed_k
        reset = model.reset
        a, n = 4, 1
        for _ in range(model.length):
            k = fixo if fixo is not None else self._k(n, a)
            m = golomb_decode(br, k, LIMIT, QBPP)
            err = unzigzag(m) if model.signed else m
            out.append(err & 0xFF)
            if fixo is None:
                a += abs(err)
                n += 1
                if n == reset:
                    a >>= 1
                    n >>= 1
        return bytes(out)

    # -- ajuda a escolher -------------------------------------------------
    def melhor_k(self, data: bytes) -> dict:
        """Compara k fixo 0..7 com o adaptativo. Devolve bytes de cada opcao."""
        base = dict(signed=self.params.get("signed", True),
                    reset=self.params.get("reset", RESET_DEFAULT))
        res = {"adaptativo": len(RiceCodec(**base).encode(data))}
        for k in range(8):
            res[f"k={k}"] = len(RiceCodec(fixed_k=k, **base).encode(data))
        return res
