"""
EDP -- Edge Directed Prediction: preditor linear *local*, reajustado ao longo
do varrimento a partir de uma janela causal (a familia do GLICBAWLS / CALIC+).

Diferenca para o `wiener`:

    wiener  ajusta uma vez a imagem toda  -> coeficientes no cabecalho
    edp     reajusta de `refit` em `refit` pixeis a partir de pixeis JA
            codificados -> *nenhum* coeficiente no cabecalho

Por isso o cabecalho do EDP e minusculo, mas a descodificacao tem de repetir
todos os ajustes -- descodificar custa o mesmo que codificar.

Determinismo
------------
Como os coeficientes sao refeitos nos dois lados, a aritmetica tem de ser
identica. Por isso o ajuste e feito *sempre* em Python puro (eliminacao de
Gauss em vírgula flutuante dupla), nunca em numpy/BLAS, cuja ordem de soma
pode variar com a maquina. Os coeficientes sao depois quantizados em
virgula fixa, e a predicao e inteira.

Formato do modelo:
    uint  n_simbolos_originais
    uint  width
    byte  Q
    byte  refit
    byte  win
    byte  span
    uint  nt
    uint  n_taps  + por tap: int dy, int dx
"""

from __future__ import annotations

from typing import List, Sequence, Tuple

from .base import BaseCodec, BaseModel, get_int, get_uint, put_int, put_uint
from ._image import ImageView, geometry, med
from .wiener import Q_DEFAULT, TAPS_VIZINHOS, _gauss, periodo_dominante

REFIT_DEFAULT = 32       # reajusta de N em N pixeis
WIN_DEFAULT = 2          # linhas anteriores usadas no treino
SPAN_DEFAULT = 10        # colunas para cada lado
NT_DEFAULT = 128         # numero maximo de amostras de treino

# Medido em 256x256: com estes valores o EDP perde ~0.15 bps para o `wiener`
# numa textura estacionaria e ganha ~0.3 bps numa imagem que muda de
# conteudo. `refit=8` ganha mais 0.35 bps, a custo de 4x o tempo.


class EDPModel(BaseModel):
    """Geometria + taps + parametros do reajuste (sem coeficientes)."""

    __slots__ = ("length", "width", "height", "q", "refit", "win", "span", "nt", "taps")

    def __init__(self, length: int, width: int, q: int, refit: int, win: int,
                 span: int, nt: int, taps: Sequence[Tuple[int, int]]) -> None:
        self.length = length
        self.width, self.height = geometry(length, width)
        self.q = q
        self.refit = refit
        self.win = win
        self.span = span
        self.nt = nt
        self.taps = list(taps)

    @classmethod
    def from_data(cls, data: bytes, width: int | None = None, q: int = Q_DEFAULT,
                  refit: int = REFIT_DEFAULT, win: int = WIN_DEFAULT,
                  span: int = SPAN_DEFAULT, nt: int = NT_DEFAULT,
                  taps: Sequence[Tuple[int, int]] | None = None,
                  period: int | str | None = "auto", **params) -> "EDPModel":
        w, h = geometry(len(data), width or 0)
        if taps is None:
            taps = list(TAPS_VIZINHOS)
            p = periodo_dominante(data, w, h) if period == "auto" else (period or 0)
            if p and p < h and p < w:
                taps += [(0, -p), (-p, 0)]
        taps = [(int(dy), int(dx)) for dy, dx in taps]
        return cls(len(data), w, q, refit, win, span, nt, taps)

    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["EDPModel", int]:
        length, offset = get_uint(data, offset)
        width, offset = get_uint(data, offset)
        q, refit, win, span = data[offset:offset + 4]
        offset += 4
        nt, offset = get_uint(data, offset)
        n, offset = get_uint(data, offset)
        taps: List[Tuple[int, int]] = []
        for _ in range(n):
            dy, offset = get_int(data, offset)
            dx, offset = get_int(data, offset)
            taps.append((dy, dx))
        return cls(length, width, q, refit, win, span, nt, taps), offset

    def to_bytes(self) -> bytes:
        out = bytearray(put_uint(self.length))
        out += put_uint(self.width)
        out += bytes([self.q, self.refit, self.win, self.span])
        out += put_uint(self.nt)
        out += put_uint(len(self.taps))
        for dy, dx in self.taps:
            out += put_int(dy) + put_int(dx)
        return bytes(out)

    def limites(self) -> Tuple[int, int, int]:
        y0 = -min(dy for dy, _ in self.taps)
        x0 = max(0, -min(dx for _, dx in self.taps))
        x1 = self.width - max(0, max(dx for _, dx in self.taps))
        return y0, x0, x1


class EDPCodec(BaseCodec):
    """Transformada preditiva: o payload tem o mesmo tamanho do input."""

    name = "edp"
    codec_id = 15
    model_cls = EDPModel

    def __init__(self, width: int | None = None, q: int = Q_DEFAULT,
                 refit: int = REFIT_DEFAULT, win: int = WIN_DEFAULT,
                 span: int = SPAN_DEFAULT, nt: int = NT_DEFAULT,
                 taps: Sequence[Tuple[int, int]] | None = None,
                 period: int | str | None = "auto", **params) -> None:
        super().__init__(width=width, q=q, refit=refit, win=win, span=span,
                         nt=nt, taps=taps, period=period, **params)

    # -- ajuste local, identico nos dois sentidos -------------------------
    @staticmethod
    def _coeficientes(img: ImageView, model: EDPModel, x: int, y: int,
                      y0: int, x0: int, x1: int) -> List[int] | None:
        """Minimos quadrados sobre as amostras causais a volta de (x, y)."""
        taps = model.taps
        n = len(taps)
        width = model.width
        amostras: List[Tuple[List[int], int]] = []
        for yy in range(max(y0, y - model.win), y + 1):
            fim = x if yy == y else min(x1, x + model.span + 1)
            ini = max(x0, x - model.span)
            for xx in range(ini, fim):
                if not (yy >= y0 and x0 <= xx < x1):
                    continue
                idx = yy * width + xx
                if idx >= model.length:
                    break
                amostras.append(
                    ([img[idx + dy * width + dx] for dy, dx in taps], img[idx]))
        if len(amostras) < n + 2:
            return None
        amostras = amostras[-model.nt:]

        G = [[0.0] * n for _ in range(n)]
        b = [0.0] * n
        for linha, alvo in amostras:
            for i in range(n):
                li = float(linha[i])
                b[i] += li * alvo
                Gi = G[i]
                for j in range(i, n):
                    Gi[j] += li * linha[j]
        for i in range(n):            # simetria + ridge
            for j in range(i):
                G[i][j] = G[j][i]
        tr = sum(G[i][i] for i in range(n)) or 1.0
        for i in range(n):
            G[i][i] += 1e-6 * tr

        c = _gauss(G, b)
        escala = 1 << model.q
        return [max(-32768, min(32767, int(round(v * escala)))) for v in c]

    def _run(self, model: EDPModel, data: bytes, decoding: bool) -> bytes:
        img = ImageView(model.width, model.height, model.length,
                        None if decoding else data)
        width, length, q = model.width, model.length, model.q
        meio = 1 << (q - 1) if q else 0
        desloc = [dy * width + dx for dy, dx in model.taps]
        y0, x0, x1 = model.limites()
        out = bytearray(length)
        coefs: List[int] | None = None
        desde = 0

        for y in range(model.height):
            base = y * width
            for x in range(width):
                idx = base + x
                if idx >= length:
                    break
                interior = y >= y0 and x0 <= x < x1
                if interior:
                    if coefs is None or desde >= model.refit:
                        novos = self._coeficientes(img, model, x, y, y0, x0, x1)
                        if novos is not None:
                            coefs = novos
                            desde = 0
                    desde += 1

                if interior and coefs is not None:
                    acc = 0
                    for c, d in zip(coefs, desloc):
                        acc += c * img[idx + d]
                    pred = (acc + meio) >> q
                else:
                    a, b, c_, _d = img.neighbours(x, y)
                    pred = med(a, b, c_)
                if pred < 0:
                    pred = 0
                elif pred > 255:
                    pred = 255

                if decoding:
                    img[idx] = (data[idx] + pred) & 0xFF
                else:
                    out[idx] = (img[idx] - pred) & 0xFF

        return img.tobytes() if decoding else bytes(out)

    def encode_payload(self, data: bytes, model: EDPModel) -> bytes:
        return self._run(model, data, decoding=False)

    def decode_payload(self, payload: bytes, model: EDPModel) -> bytes:
        return self._run(model, payload, decoding=True)
