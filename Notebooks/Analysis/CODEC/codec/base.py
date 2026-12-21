"""
Infraestrutura comum a todos os codecs do pacote.

Todos os codecs seguem *exactamente* a mesma estrutura:

    XxxModel(BaseModel)     -- o "objecto" do codec: tudo aquilo de que o
                               descodificador precisa para além do payload
                               comprimido (tabela de códigos, geometria da
                               imagem, numero de simbolos, ...).

        .from_data(data, **params)   bytes  -> objecto   (analise dos dados)
        .parse(blob, offset)         bytes  -> objecto   (parsing)
        .to_bytes()                  objecto -> bytes    (serializacao)

    XxxCodec(BaseCodec)

        .encode(data: bytes) -> bytes    cabecalho(modelo) + payload
        .decode(data: bytes) -> bytes    stream completa -> dados originais

O output de `encode` e sempre auto-contido: MAGIC + id + versao + modelo
serializado + payload. E portanto analisavel como se fosse um ficheiro
carregado do disco (que e o objectivo: medir entropia do resultado).
"""

from __future__ import annotations

import abc
from typing import Any, Dict, Tuple

MAGIC = b"LC"
VERSION = 1


# ---------------------------------------------------------------------------
# inteiros de tamanho variavel (LEB128) -- usados nos cabecalhos dos modelos
# ---------------------------------------------------------------------------
def put_uint(value: int) -> bytes:
    """Serializa um inteiro >= 0 em LEB128 (1 byte para valores < 128)."""
    if value < 0:
        raise ValueError("put_uint so aceita inteiros >= 0")
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def get_uint(data: bytes, offset: int = 0) -> Tuple[int, int]:
    """Le um LEB128. Devolve (valor, novo_offset)."""
    value = 0
    shift = 0
    while True:
        byte = data[offset]
        offset += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, offset
        shift += 7


def put_int(value: int) -> bytes:
    """Inteiro com sinal via zig-zag + LEB128."""
    return put_uint((value << 1) ^ (value >> 63) if value >= 0 else ((-value - 1) << 1) | 1)


def get_int(data: bytes, offset: int = 0) -> Tuple[int, int]:
    raw, offset = get_uint(data, offset)
    return (raw >> 1) if raw % 2 == 0 else -((raw >> 1) + 1), offset


# ---------------------------------------------------------------------------
# modelo
# ---------------------------------------------------------------------------
class BaseModel(abc.ABC):
    """Parametros/tabelas que viajam no cabecalho da stream comprimida."""

    __slots__ = ()

    # --- construcao a partir dos dados em bruto --------------------------
    @classmethod
    @abc.abstractmethod
    def from_data(cls, data: bytes, **params: Any) -> "BaseModel":
        """Analisa os dados originais e constroi o modelo."""

    # --- parsing: bytes -> objecto ---------------------------------------
    @classmethod
    @abc.abstractmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["BaseModel", int]:
        """Le o modelo de `data` a partir de `offset`.

        Devolve (modelo, offset_apos_o_modelo).
        """

    # --- serializacao: objecto -> bytes ----------------------------------
    @abc.abstractmethod
    def to_bytes(self) -> bytes:
        """Representacao binaria reversivel atraves de `parse`."""

    def __repr__(self) -> str:  # pragma: no cover - apenas conveniencia
        fields = {s: getattr(self, s) for s in getattr(self, "__slots__", ())}
        inner = ", ".join(
            f"{k}={v!r}" if not isinstance(v, (list, dict, bytes)) else f"{k}=<{len(v)}>"
            for k, v in fields.items()
        )
        return f"{type(self).__name__}({inner})"


# ---------------------------------------------------------------------------
# codec
# ---------------------------------------------------------------------------
class BaseCodec(abc.ABC):
    """Esqueleto comum: cabecalho + payload.

    As subclasses so tem de implementar `encode_payload` e `decode_payload`
    (e declarar `name`, `codec_id` e `model_cls`).
    """

    name: str = ""
    codec_id: int = 0
    model_cls: type = BaseModel

    def __init__(self, **params: Any) -> None:
        self.params: Dict[str, Any] = params

    # --- modelo ----------------------------------------------------------
    def build_model(self, data: bytes) -> BaseModel:
        """Dados em bruto -> objecto/modelo do codec."""
        return self.model_cls.from_data(data, **self.params)

    def serialize_model(self, model: BaseModel) -> bytes:
        """Objecto -> bytes (inclui o cabecalho do contentor)."""
        return MAGIC + bytes([self.codec_id, VERSION]) + model.to_bytes()

    def parse(self, stream: bytes, offset: int = 0) -> Tuple[BaseModel, int]:
        """Bytes -> objecto/modelo (valida MAGIC e o id do codec)."""
        if stream[offset:offset + 2] != MAGIC:
            raise ValueError("stream invalida: MAGIC em falta")
        codec_id = stream[offset + 2]
        version = stream[offset + 3]
        if codec_id != self.codec_id:
            raise ValueError(
                f"stream de outro codec (id={codec_id}, esperado {self.codec_id})"
            )
        if version != VERSION:
            raise ValueError(f"versao {version} nao suportada")
        return self.model_cls.parse(stream, offset + 4)

    # --- payload (implementado por cada codec) ---------------------------
    @abc.abstractmethod
    def encode_payload(self, data: bytes, model: BaseModel) -> bytes:
        ...

    @abc.abstractmethod
    def decode_payload(self, payload: bytes, model: BaseModel) -> bytes:
        ...

    # --- API publica ------------------------------------------------------
    def encode(self, data: bytes) -> bytes:
        """bytes -> bytes (modelo + dados comprimidos, tudo incluido)."""
        data = bytes(data)
        model = self.build_model(data)
        return self.serialize_model(model) + self.encode_payload(data, model)

    def decode(self, stream: bytes) -> bytes:
        """bytes -> bytes (inverso exacto de `encode`)."""
        stream = bytes(stream)
        model, offset = self.parse(stream)
        return self.decode_payload(stream[offset:], model)

    # --- utilitarios ------------------------------------------------------
    def ratio(self, data: bytes) -> float:
        """Taxa de compressao (len_original / len_comprimido)."""
        encoded = self.encode(data)
        return len(data) / len(encoded) if encoded else 0.0

    def __repr__(self) -> str:  # pragma: no cover
        return f"{type(self).__name__}({self.params})"
