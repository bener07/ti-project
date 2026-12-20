"""
Selector por pagina: experimenta varias cadeias e guarda a que der menos bytes.

Foi o que rendeu mais em todo o estudo: 5.611 bps contra 5.831 do `jpegls`
sozinho no conjunto Brodatz de 32 paginas (16.25 MB -> 11.17 MB).

Como decide
-----------
1. Mede H(X) e H(residuo do MED) -- uma passagem de numpy, ~19 ms.
2. Se `H0 - H(MED) < limiar` (0.65), a predicao quase nao rende nesta
   pagina: acrescenta o `lzma` aos candidatos. E o unico metodo que apanha
   duplicacao longa nao alinhada a grelha (na pagina 22 do Brodatz leva
   7.18 -> 3.80 bps), e ganha tambem onde prever *piora*.
3. Codifica com todos os candidatos e fica com o menor.
4. O cabecalho guarda quantas camadas tem e que codecs sao.

Uma cadeia e so codificacao encaixada: `("calic", "ans")` quer dizer
`ans.encode(calic.encode(dados))`. Como cada stream leva o seu proprio
cabecalho, descodificar e chamar `decode` tantas vezes quantas as camadas.

Formato do modelo:
    uint  n_simbolos_originais
    uint  width
    byte  n_camadas
    n_camadas bytes com o codec_id de cada camada (de fora para dentro)
"""

from __future__ import annotations

from typing import List, Sequence, Tuple

from .base import BaseCodec, BaseModel, get_uint, put_uint
from ._image import geometry

LIMIAR_LZMA = 0.65
CANDIDATOS_BASE: List[Tuple[str, ...]] = [("jpegls",), ("calic", "ans")]
CANDIDATO_LZMA: Tuple[str, ...] = ("lzma",)


def ganho_de_predicao(data: bytes, width: int) -> float:
    """H(X) - H(residuo do MED), em bits/simbolo.

    Perto de zero (ou negativo) significa que prever nao rende nesta pagina.
    """
    from .analysis import entropy
    if not data:
        return 0.0
    try:
        from .predictors import entropias
        return entropy(data) - entropias(data, width)[8][1]
    except Exception:
        return 0.0          # sem numpy: nao decide, deixa o lzma entrar


class AutoModel(BaseModel):
    """Geometria + a cadeia de codecs escolhida."""

    __slots__ = ("length", "width", "height", "cadeia")

    def __init__(self, length: int, width: int, cadeia: Sequence[int]) -> None:
        self.length = length
        self.width, self.height = geometry(length, width)
        self.cadeia = list(cadeia)          # codec_id de fora para dentro

    @classmethod
    def from_data(cls, data: bytes, width: int | None = None, **params) -> "AutoModel":
        from . import get_codec
        codec = AutoCodec(width=width, **params)
        return codec._escolher(data)[0]

    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["AutoModel", int]:
        length, offset = get_uint(data, offset)
        width, offset = get_uint(data, offset)
        n = data[offset]
        offset += 1
        cadeia = list(data[offset:offset + n])
        return cls(length, width, cadeia), offset + n

    def to_bytes(self) -> bytes:
        return (put_uint(self.length) + put_uint(self.width)
                + bytes([len(self.cadeia)]) + bytes(self.cadeia))

    @property
    def nomes(self) -> List[str]:
        from . import _BY_ID
        return [_BY_ID[i].name if i in _BY_ID else f"id{i}" for i in self.cadeia]


class AutoCodec(BaseCodec):
    name = "auto"
    codec_id = 17
    model_cls = AutoModel

    def __init__(self, width: int | None = None,
                 candidatos: Sequence[Sequence[str]] | None = None,
                 limiar_lzma: float = LIMIAR_LZMA, **params) -> None:
        super().__init__(width=width, **params)
        self.candidatos = [tuple(c) for c in (candidatos or CANDIDATOS_BASE)]
        self.limiar_lzma = limiar_lzma
        self._cache: Tuple[bytes, AutoModel, bytes] | None = None

    # -- cadeias ----------------------------------------------------------
    def _cadeias(self, data: bytes, width: int) -> List[Tuple[str, ...]]:
        cs = list(self.candidatos)
        if CANDIDATO_LZMA not in cs:
            if ganho_de_predicao(data, width) < self.limiar_lzma:
                cs.append(CANDIDATO_LZMA)
        return cs

    def _codificar_cadeia(self, data: bytes, nomes: Sequence[str],
                          width: int) -> Tuple[bytes, List[int]]:
        """Aplica os codecs por ordem; devolve (stream, ids de fora para dentro)."""
        from . import get_codec
        fluxo = data
        ids: List[int] = []
        for nome in nomes:                       # o primeiro e o mais interior
            c = get_codec(nome, width=width) if self._aceita_width(nome) else get_codec(nome)
            fluxo = c.encode(fluxo)
            ids.append(c.codec_id)
        ids.reverse()                            # de fora para dentro
        return fluxo, ids

    @staticmethod
    def _aceita_width(nome: str) -> bool:
        from . import CODECS
        cls = CODECS[nome]
        return "width" in cls.__init__.__code__.co_varnames

    # -- escolha ------------------------------------------------------------
    def _escolher(self, data: bytes) -> Tuple[AutoModel, bytes]:
        if self._cache is not None and self._cache[0] == data:
            return self._cache[1], self._cache[2]
        w, _h = geometry(len(data), self.params.get("width") or 0)
        melhor = None
        for nomes in self._cadeias(data, w):
            fluxo, ids = self._codificar_cadeia(data, nomes, w)
            if melhor is None or len(fluxo) < len(melhor[1]):
                melhor = (ids, fluxo)
        if melhor is None:
            raise ValueError("nenhum candidato")
        model = AutoModel(len(data), w, melhor[0])
        self._cache = (data, model, melhor[1])
        return model, melhor[1]

    # -- API ----------------------------------------------------------------
    def encode(self, data: bytes) -> bytes:
        data = bytes(data)
        model, payload = self._escolher(data)
        return self.serialize_model(model) + payload

    def build_model(self, data: bytes) -> AutoModel:
        return self._escolher(bytes(data))[0]

    def encode_payload(self, data: bytes, model: AutoModel) -> bytes:
        return self._escolher(bytes(data))[1]

    def decode_payload(self, payload: bytes, model: AutoModel) -> bytes:
        from . import decode
        fluxo = payload
        for _ in model.cadeia:                   # uma chamada por camada
            fluxo = decode(fluxo)
        return fluxo[:model.length]

    # -- relatorio ----------------------------------------------------------
    def relatorio(self, data: bytes) -> dict:
        """{cadeia: bytes} de todos os candidatos, mais a decisao do lzma."""
        data = bytes(data)
        w, _h = geometry(len(data), self.params.get("width") or 0)
        g = ganho_de_predicao(data, w)
        out = {"ganho_predicao": g, "lzma_incluido": g < self.limiar_lzma,
               "candidatos": {}}
        for nomes in self._cadeias(data, w):
            fluxo, _ids = self._codificar_cadeia(data, nomes, w)
            out["candidatos"]["+".join(nomes)] = len(fluxo)
        if out["candidatos"]:
            out["escolhido"] = min(out["candidatos"], key=out["candidatos"].get)
        return out
