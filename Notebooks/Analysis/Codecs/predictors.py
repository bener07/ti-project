"""
Codec preditivo com os 8 modos do JPEG lossless, escolhidos por entropia.

    1  A            (vizinho da esquerda, W)
    2  B            (vizinho de cima, N)
    3  C            (diagonal, NW)
    4  A + B - C    (preditor de plano)
    5  A + (B-C)/2
    6  B + (A-C)/2
    7  (A + B)/2
    8  MED          (o do LOCO-I / JPEG-LS)

"/2" e deslocamento aritmetico de 1 bit, como no ITU-T T.81 anexo H.

Ao contrario do `jpegls`, isto e *so* o andar de descorrelacao: a saida sao
os residuos (mesmo tamanho do input), prontos para a analise de entropia ou
para encadear com `ans`, `rice`, `huffman`, `lzma`.

Sem `mode`, os 8 residuos sao calculados de uma vez com numpy e fica o de
menor entropia. O modo escolhido vai num byte do cabecalho, por isso a
descodificacao nao repete a escolha.

Formato do modelo:
    uint  n_simbolos_originais
    uint  width
    byte  mode (1..8)
"""

from __future__ import annotations

from typing import Dict, Tuple

try:
    import numpy as _np
except ImportError:
    _np = None

from .base import BaseCodec, BaseModel, get_uint, put_uint
from ._image import ImageView, geometry, med

NOMES = {
    1: "A",
    2: "B",
    3: "C",
    4: "A+B-C",
    5: "A+(B-C)/2",
    6: "B+(A-C)/2",
    7: "(A+B)/2",
    8: "MED",
    9: "Paeth"
}
FUNCOES = {
    1: lambda a, b, c: a,
    2: lambda a, b, c: b,
    3: lambda a, b, c: c,
    4: lambda a, b, c: a + b - c,
    5: lambda a, b, c: a + ((b - c) >> 1),
    6: lambda a, b, c: b + ((a - c) >> 1),
    7: lambda a, b, c: (a + b) >> 1,
    8: med,
    9: lambda A,B,C: _np.where(( _np.abs(B - C) <= _np.abs(A-C))&( _np.abs(B-C) <= _np.abs(A+B-2*C)), A, _np.where(_np.abs(A-C)<=_np.abs(A+B-2*C), B, C))
}
MODO_MED = 8


# ---------------------------------------------------------------------------
# calculo vectorizado dos 8 residuos
# ---------------------------------------------------------------------------
def _vizinhos(im):
    """(A, B, C) com as mesmas regras de fronteira do descodificador.

        primeira linha : b = c = 0 ; a = pixel a esquerda (0 em x = 0)
        primeira coluna: a = c = b
    """
    A = _np.zeros_like(im)
    B = _np.zeros_like(im)
    C = _np.zeros_like(im)
    A[:, 1:] = im[:, :-1]
    B[1:, :] = im[:-1, :]
    C[1:, 1:] = im[:-1, :-1]
    A[1:, 0] = B[1:, 0]
    C[1:, 0] = B[1:, 0]
    return A, B, C


def residuos(data: bytes, width: int, height: int | None = None) -> Dict[int, bytes]:
    """{modo: residuos} para os 8 modos, do tamanho exacto de `data`."""
    if _np is None:
        raise ImportError("residuos precisa de numpy")
    n = len(data)
    w, h = geometry(n, width)
    if height is not None:
        h = height
    if not n:
        return {m: b"" for m in NOMES}
    bruto = data[:w * h]
    if len(bruto) < w * h:
        bruto = bytes(bruto) + bytes(w * h - len(bruto))
    im = _np.frombuffer(bruto, dtype=_np.uint8).reshape(h, w).astype(_np.int32)

    A, B, C = _vizinhos(im)
    plano = A + B - C
    menor = _np.minimum(A, B)
    maior = _np.maximum(A, B)
    preds = {
        1: A,
        2: B,
        3: C,
        4: plano,
        5: A + ((B - C) >> 1),
        6: B + ((A - C) >> 1),
        7: (A + B) >> 1,
        8: _np.where(C >= maior, menor, _np.where(C <= menor, maior, plano)),
        9: _np.where(( _np.abs(B - C) <= _np.abs(A-C))&( _np.abs(B-C) <= _np.abs(A+B-2*C)), A, _np.where(_np.abs(A-C)<=_np.abs(A+B-2*C), B, C))
    }
    return {m: ((im - pr) & 0xFF).astype(_np.uint8).tobytes()[:n]
            for m, pr in preds.items()}


def entropias(data: bytes, width: int, height: int | None = None) -> Dict[int, tuple]:
    """{modo: (nome, entropia em bits/simbolo)} -- tabela para o relatorio."""
    out = {}
    for m, res in residuos(data, width, height).items():
        if not res:
            out[m] = (NOMES[m], 0.0)
            continue
        cont = _np.bincount(_np.frombuffer(res, dtype=_np.uint8), minlength=256)
        p = cont[cont > 0] / len(res)
        out[m] = (NOMES[m], float(-(p * _np.log2(p)).sum() + 0.0))
    return out


def melhor_modo(data: bytes, width: int, height: int | None = None) -> int:
    """Modo 1..8 de menor entropia (8 se nao houver numpy ou dados)."""
    if _np is None or not data:
        return MODO_MED
    try:
        tab = entropias(data, width, height)
    except Exception:
        return MODO_MED
    return min(tab, key=lambda m: (tab[m][1], m)) if tab else MODO_MED


class PredictorModel(BaseModel):
    """Geometria + modo do preditor."""

    __slots__ = ("length", "width", "height", "mode")

    def __init__(self, length: int, width: int, mode: int = MODO_MED) -> None:
        self.length = length
        self.width, self.height = geometry(length, width)
        if mode not in NOMES:
            raise ValueError(f"modo invalido: {mode} (1..8)")
        self.mode = mode

    @classmethod
    def from_data(cls, data: bytes, width: int | None = None,
                  mode: int | None = None, **params) -> "PredictorModel":
        w, _h = geometry(len(data), width or 0)
        if mode is None:
            mode = melhor_modo(data, w)
        return cls(len(data), w, mode)

    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["PredictorModel", int]:
        length, offset = get_uint(data, offset)
        width, offset = get_uint(data, offset)
        return cls(length, width, data[offset]), offset + 1

    def to_bytes(self) -> bytes:
        return put_uint(self.length) + put_uint(self.width) + bytes([self.mode])

    @property
    def nome(self) -> str:
        return NOMES[self.mode]


class PredictorCodec(BaseCodec):
    """Transformada preditiva: o payload tem o mesmo tamanho do input."""

    name = "predictor"
    codec_id = 16
    model_cls = PredictorModel

    def __init__(self, width: int | None = None, mode: int | None = None,
                 **params) -> None:
        super().__init__(width=width, mode=mode, **params)

    def encode_payload(self, data: bytes, model: PredictorModel) -> bytes:
        if _np is not None and data:
            return residuos(data, model.width, model.height)[model.mode]
        return self._lento(model, data, decoding=False)

    def decode_payload(self, payload: bytes, model: PredictorModel) -> bytes:
        return self._lento(model, payload, decoding=True)

    # -- ciclo sequencial: obrigatorio na descodificacao -------------------
    def _lento(self, model: PredictorModel, data: bytes, decoding: bool) -> bytes:
        img = ImageView(model.width, model.height, model.length,
                        None if decoding else data)
        f = FUNCOES[model.mode]
        width, length = model.width, model.length
        out = bytearray(length)
        for y in range(model.height):
            base = y * width
            for x in range(width):
                idx = base + x
                if idx >= length:
                    break
                a, b, c, _d = img.neighbours(x, y)
                pred = f(a, b, c)
                if decoding:
                    img[idx] = (data[idx] + pred) & 0xFF
                else:
                    out[idx] = (img[idx] - pred) & 0xFF
        return img.tobytes() if decoding else bytes(out)

    # -- comparacao -------------------------------------------------------
    def comparar(self, data: bytes, codec_entropico: str | None = "ans") -> dict:
        """{modo: (nome, H, bytes_apos_codificacao)}.

        Com `codec_entropico=None` devolve so as entropias.
        """
        from . import get_codec
        w = self.params.get("width")
        tab = entropias(data, *geometry(len(data), w or 0))
        res = residuos(data, *geometry(len(data), w or 0))
        out = {}
        for m in sorted(NOMES):
            n = len(get_codec(codec_entropico).encode(res[m])) if codec_entropico else 0
            out[m] = (tab[m][0], tab[m][1], n)
        return out
