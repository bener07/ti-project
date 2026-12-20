"""
bellAI -- modelo de probabilidade dos pixeis a partir da predicao do Wiener.

O Wiener da a predicao de cada pixel. O bellAI diz, para cada
pixel, qual a probabilidade de cada valor v = 0..255, usando so pixeis ja
codificados. O codificador final codifica o pixel com ~ -log2 P(valor real) bits.

Distribuicao de cada pixel: logistica discretizada com centro mu e largura s

    P(v) = [F((v+1/2-mu)/s) - F((v-1/2-mu)/s)] / [F((255.5-mu)/s) - F((-0.5-mu)/s)]
    F(z) = 1 / (1 + exp(-z))

Centro (predicao do Wiener corrigida):
    mu = p + la0 + la1 eW + la2 eN + la3 eNW + la4 eNE + la5 eWW + la6 eWWW
           + sum_k ka[c,k] * (vizinho_k - p)          k = W, N, NW, NE, WW, NN

Largura (tamanho esperado do erro):
    ln s = th0 + th1 ln(1+E) + th2 ln(1+M3) + th3 ln(1+M8) + th4 ln(1+ML)
               + th5 ln(1+G) + th6 ln(1+ML32)

    p    = predicao do Wiener sem arredondar (p16 / 16)
    e?   = erros ja codificados nos vizinhos (W, N, NW, NE, WW, WWW)
    E    = 2|eW| + 2|eN| + |eNW| + |eNE| + |eWW| + |eNN|
    M3   = media de |e| nas linhas y-3..y-1, colunas x-3..x+3
    M8   = media de |e| nas linhas y-8..y-1, colunas x-8..x+8
    ML   = media de |e| nos 6 pixeis a esquerda;  ML32 = nos 32 a esquerda
    G    = |W-NW| + |N-NW| + |N-NE|
    c    = classe do pixel (0..11) = nivel de ruido (0..3) x direccao (0..2)
           nivel de ruido: soma dos |e| da janela de M8 comparada com 3 limites
           direccao: d = dv - dh; dh = |W-WW|+|N-NW|+|N-NE|, dv = |W-NW|+|N-NN|+|NE-NNE|
                     0 se d < -8, 1 se -8 <= d < 8, 2 se d >= 8

Parametros (escolhidos pelo codificador para dar o menor total de bits, e
guardados no cabecalho): 7 th, 7 la, 3 limites, 12 x 6 ka.

Toda a parte usada na descodificacao e aritmetica inteira: s e mu sao
quantizados a 1/16, as probabilidades sao inteiros com soma 2^16.

Entrada: os bytes da imagem e o WienerModel do teu codec wiener
(get_codec("wiener", width=w).build_model(raw)). O bellAI calcula a predicao
do Wiener com esses coeficientes (sem arredondar), porque o codec wiener so
entrega o erro arredondado.

Uso (codificacao):
    wm = get_codec("wiener", width=w).build_model(raw)
    modelo = BellAI.ajustar(raw, wm)
    inicio, freq = modelo.probabilidades(raw, wm)   # um par por pixel, para o codificador
    modelo.bits(raw, wm)                            # total exacto de bits
    modelo.to_bytes() / BellAI.parse(dados, offset)

Uso (descodificacao, pixel a pixel):
    est = modelo.estado(wm)
    est.linha(y, I)                     # uma vez por linha (I: linhas ja descodificadas)
    dist, pint = est.pixel(x, linha)    # distribuicao do pixel x e predicao do Wiener
    v = ... o codificador descodifica o valor com dist ...
    est.registar(x, v, pint)            # guarda o erro v - pint
    est.fim_linha()
"""

from __future__ import annotations

from bisect import bisect_right
from typing import List, Sequence, Tuple

import numpy as np

from .base import get_int, put_int
from .wiener import WienerModel

QP = 12                      # virgula fixa dos parametros
T_BITS = 16                  # as probabilidades sao inteiros com soma 2^T_BITS
T = 1 << T_BITS
NS = 120                     # larguras: ln s = -2 + k/16, k = 0..119
NF = 16                      # centro em passos de 1/16
W3, W8, LEFT = (3, 3), (8, 8), 6
LEFT2 = 32
N3 = W3[0] * (2 * W3[1] + 1)
N8 = W8[0] * (2 * W8[1] + 1)
EMAX = 255
NTH, NLA = 7, 7
NRU, NDIR = 4, 3             # classes: 4 niveis de ruido x 3 direccoes
NCL = NRU * NDIR
KT = 6                       # vizinhos corrigidos por classe: W, N, NW, NE, WW, NN
DIR_LIM = 8
NKA = NCL * KT



# ---------------------------------------------------------------------------
# predicao do Wiener a partir do WienerModel da framework
# (o codec wiener so entrega o erro arredondado; o bellAI precisa tambem da
#  predicao sem arredondar, p16, e da predicao pixel a pixel ao descodificar)
# ---------------------------------------------------------------------------
def _shift(a: np.ndarray, dy: int, dx: int) -> np.ndarray:
    """a[y-dy, x-dx], 0 fora da imagem"""
    h, w = a.shape
    out = np.zeros_like(a)
    if dy >= h or abs(dx) >= w:
        return out
    ys, yd = slice(dy, h), slice(0, h - dy)
    if dx >= 0:
        out[ys, dx:] = a[yd, :w - dx]
    else:
        out[ys, :w + dx] = a[yd, -dx:]
    return out


def _grelha(data: bytes, wm: WienerModel) -> np.ndarray:
    """bytes -> imagem h x w (a ultima linha incompleta e preenchida com 0)"""
    buf = np.zeros(wm.width * wm.height, np.uint8)
    buf[:wm.length] = np.frombuffer(data[:wm.length], np.uint8)
    return buf.reshape(wm.height, wm.width).astype(np.int64)


def _predicao(I: np.ndarray, wm: WienerModel) -> Tuple[np.ndarray, np.ndarray]:
    """(pint, p16) de todos os pixeis, vectorizado (so codificacao)"""
    h, w = I.shape
    q = wm.q
    y0, x0, x1 = wm.limites()
    A = I.astype(np.int64)
    acc = np.zeros_like(A)
    for c, (dy, dx) in zip(wm.coefs, wm.taps):
        acc += c * _shift(A, -dy, -dx)
    zona = np.zeros((h, w), bool)
    zona[y0:, x0:x1] = True
    W, N, NW = _shift(A, 0, 1), _shift(A, 1, 0), _shift(A, 1, 1)
    mx, mn = np.maximum(W, N), np.minimum(W, N)
    med = np.where(NW >= mx, mn, np.where(NW <= mn, mx, W + N - NW))
    meio = 1 << (q - 1) if q else 0
    pint = np.clip(np.where(zona, (acc + meio) >> q, med), 0, 255)
    sh = q - 4
    p16 = (acc + (1 << (sh - 1))) >> sh if sh > 0 else acc << (-sh)
    p16 = np.where(zona, p16, med << 4)
    return pint, p16



class _PreditorPixel:
    """Predicao do Wiener pixel a pixel, para a descodificacao (o pixel
    depende do da esquerda, que so se conhece depois de descodificado)."""

    def __init__(self, wm: WienerModel) -> None:
        self.wm = wm
        self.q = wm.q
        self.y0, self.x0, self.x1 = wm.limites()
        self.meio = 1 << (self.q - 1) if self.q else 0
        self.sh = self.q - 4
        self.rnd16 = 1 << (self.sh - 1) if self.sh > 0 else 0
        self.taps_cima = [(c, dy, dx) for c, (dy, dx) in zip(wm.coefs, wm.taps) if dy < 0]
        self.taps_linha = [(c, dx) for c, (dy, dx) in zip(wm.coefs, wm.taps) if dy == 0]

    def linha(self, y: int, I: np.ndarray) -> None:
        """parte da soma que so usa linhas de cima (ja descodificadas)"""
        w = I.shape[1]
        self.na_zona = y >= self.y0
        self.cima = (I[y - 1] if y >= 1 else np.zeros(w, np.int64)).tolist()
        if self.na_zona and self.x1 > self.x0:
            acc = np.zeros(w, np.int64)
            for c, dy, dx in self.taps_cima:
                acc[self.x0:self.x1] += c * I[y + dy, self.x0 + dx:self.x1 + dx]
            self.acc_cima = acc.tolist()

    def pixel(self, x: int, linha_atual: List[int]) -> Tuple[int, int]:
        """(pint, p16) do pixel x; linha_atual tem os pixeis ja descodificados"""
        W = linha_atual[x - 1] if x else 0
        if self.na_zona and self.x0 <= x < self.x1:
            acc = self.acc_cima[x]
            for c, dx in self.taps_linha:
                acc += c * linha_atual[x + dx]
            pint = (acc + self.meio) >> self.q
            p16 = (acc + self.rnd16) >> self.sh if self.sh > 0 else acc << (-self.sh)
        else:
            N = self.cima[x]
            NW = self.cima[x - 1] if x else 0
            mx, mn = (W, N) if W > N else (N, W)
            pint = mn if NW >= mx else mx if NW <= mn else W + N - NW
            p16 = pint << 4
        return (0 if pint < 0 else 255 if pint > 255 else pint), p16


# ---------------------------------------------------------------------------
# medidas causais (vectorizadas)
# ---------------------------------------------------------------------------
def _box_acima(z: np.ndarray, R: int, C: int) -> np.ndarray:
    """soma de z em [y-R, y-1] x [x-C, x+C]"""
    h, w = z.shape
    c = np.pad(np.pad(z, ((R + 1, 0), (C + 1, C))).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    y = np.arange(h)[:, None]
    x = np.arange(w)[None, :]
    return (c[y + R + 1, x + 2 * C + 2] - c[y + 1, x + 2 * C + 2]
            - c[y + R + 1, x + 1] + c[y + 1, x + 1])


def _box_linha(z: np.ndarray, y: int, R: int, C: int) -> List[int]:
    """_box_acima so para a linha y (descodificador)"""
    w = z.shape[1]
    col = z[max(0, y - R):y].sum(0) if y > 0 else np.zeros(w, np.int64)
    p = np.concatenate([np.zeros(C + 1, np.int64), col, np.zeros(C, np.int64)]).cumsum()
    x = np.arange(w)
    return (p[x + 2 * C + 1] - p[x]).tolist()


def _left(z: np.ndarray, L: int = LEFT) -> np.ndarray:
    """soma de z nos L pixeis a esquerda, na mesma linha"""
    c = np.pad(z, ((0, 0), (L + 1, 0))).cumsum(1)
    x = np.arange(z.shape[1])
    return c[:, x + L] - c[:, x]


# ---------------------------------------------------------------------------
# predicao wiener (vectorizada no codificador, escalar no descodificador)
# ---------------------------------------------------------------------------

def _vizinhos(I: np.ndarray):
    """W, N, NW, NE, WW, NN, NNE (0 fora da imagem)"""
    A = I.astype(np.int64)
    return (_shift(A, 0, 1), _shift(A, 1, 0), _shift(A, 1, 1), _shift(A, 1, -1),
            _shift(A, 0, 2), _shift(A, 2, 0), _shift(A, 2, -1))


def _classes(I: np.ndarray, S8: np.ndarray, lim: Sequence[int]) -> np.ndarray:
    """classe de cada pixel = nivel de ruido (0..3) x direccao (0..2).
    Nivel de ruido: soma S8 dos |erros| na janela de cima, comparada com 3 limites.
    Direccao: compara a variacao horizontal (dh) com a vertical (dv) a volta."""
    W, N, NW, NE, WW, NN, NNE = _vizinhos(I)
    dh = np.abs(W - WW) + np.abs(N - NW) + np.abs(N - NE)
    dv = np.abs(W - NW) + np.abs(N - NN) + np.abs(NE - NNE)
    d = dv - dh
    dirc = (d >= -DIR_LIM).astype(np.int64) + (d >= DIR_LIM)
    ru = (S8 >= lim[0]).astype(np.int64) + (S8 >= lim[1]) + (S8 >= lim[2])
    return ru * NDIR + dirc


def _features(I: np.ndarray, e: np.ndarray):
    ae = np.minimum(np.abs(e), EMAX)
    s = lambda dy, dx: _shift(ae, dy, dx)
    E = 2 * s(0, 1) + 2 * s(1, 0) + s(1, 1) + s(1, -1) + s(0, 2) + s(2, 0)
    A = I.astype(np.int64)
    W_, N_, NW_, NE_ = _shift(A, 0, 1), _shift(A, 1, 0), _shift(A, 1, 1), _shift(A, 1, -1)
    G = np.abs(W_ - NW_) + np.abs(N_ - NW_) + np.abs(N_ - NE_)
    nb = [_shift(e, 0, 1), _shift(e, 1, 0), _shift(e, 1, 1), _shift(e, 1, -1),
          _shift(e, 0, 2), _shift(e, 0, 3)]                     # eW eN eNW eNE eWW eWWW
    return (E, _box_acima(ae, *W3), _box_acima(ae, *W8), _left(ae), _left(ae, LEFT2),
            G, nb)



# ---------------------------------------------------------------------------
# tabelas (iguais nos dois sentidos)
# ---------------------------------------------------------------------------
def _luts(th: Sequence[int]):
    def lut(t, n, amax):
        return np.round(t * np.log1p(np.arange(amax + 1) / n)).astype(np.int64)
    return (lut(th[1], 1.0, 8 * EMAX), lut(th[2], N3, N3 * EMAX),
            lut(th[3], N8, N8 * EMAX), lut(th[4], LEFT, LEFT * EMAX),
            lut(th[5], 1.0, 3 * 255), lut(th[6], LEFT2, LEFT2 * EMAX))


_CUM = None


def _cum() -> np.ndarray:
    """cum[k_s, f, k]: frequencia cumulativa (total 2^16, minimo 1) da logistica
    com escala exp(-2+k_s/16) e centro f/16, para d = -256..255 (fronteira k =
    d + 256 -> d - 1/2)."""
    global _CUM
    if _CUM is None:
        s = np.exp(-2.0 + np.arange(NS) / 16.0)[:, None, None]
        c = (np.arange(NF) / NF)[None, :, None]
        x = (np.arange(513) - 256.5)[None, None, :] - c
        F = 0.5 * (1.0 + np.tanh(0.5 * x / s))
        Fn = (F - F[..., :1]) / (F[..., -1:] - F[..., :1])
        cum = np.floor(Fn * (T - 512)).astype(np.int64) + np.arange(513)
        cum[..., 0], cum[..., -1] = 0, T
        _CUM = cum
    return _CUM


def _contexto(th, la, L, E, S3, S8, SL, SL2, G, p16, eW, eN, eNW, eNE, eWW, eWWW, kap=0):
    """(k_s, mu16): escala quantizada e centro em 1/16 de nivel.
    kap = soma dos coeficientes da classe x (16*vizinho - p16).
    Aritmetica inteira; serve para escalares e arrays numpy."""
    z = th[0] + L[0][E] + L[1][S3] + L[2][S8] + L[3][SL] + L[4][G] + L[5][SL2]
    ks = (z + 2 * (1 << QP) + 128) >> 8
    b = (la[0] + la[1] * eW + la[2] * eN + la[3] * eNW + la[4] * eNE
         + la[5] * eWW + la[6] * eWWW)
    mu16 = p16 + ((16 * b + kap + 2048) >> 12)
    return ks, mu16, None



def _ajusta(I, e, p16, iters=30, nsamp=30000, seed=0):
    """Maxima verosimilhanca dos 11 parametros (= minimo de bits) numa amostra
    de pixeis. Metodo de Newton com a aproximacao BHHH da Hessiana
    (H ~ J^T J, J = gradientes por pixel), amortecimento Levenberg-Marquardt e
    procura em linha. Converge em ~10-20 passos."""
    E, S3, S8, SL, SL2, G, nb = _features(I, e)
    n = I.size
    phi = np.stack([np.ones(n), np.log1p(E.ravel()), np.log1p(S3.ravel() / N3),
                    np.log1p(S8.ravel() / N8), np.log1p(SL.ravel() / LEFT),
                    np.log1p(G.ravel()), np.log1p(SL2.ravel() / LEFT2)], 1)
    lim = [int(t) for t in np.quantile(S8, [0.25, 0.5, 0.75])]
    cls = _classes(I, S8, lim).ravel()
    pf = p16.ravel() / 16.0
    X = _vizinhos(I)[:KT]
    extra = []
    for c in range(NCL):                       # (vizinho - predicao) so na classe c
        mc = cls == c
        extra += [np.where(mc, X[k].ravel() - pf, 0.0) for k in range(KT)]
    psi = np.stack([np.ones(n)] + [x.ravel().astype(float) for x in nb] + extra, 1)
    v = I.ravel().astype(float)
    p = pf
    if n > nsamp:
        idx = np.random.default_rng(seed).choice(n, nsamp, replace=False)
        phi, psi, v, p = phi[idx], psi[idx], v[idx], p[idx]
    sig = lambda u: 0.5 * (1.0 + np.tanh(0.5 * u))

    def avalia(par, grad=True):
        s = np.exp(np.clip(phi @ par[:NTH], -2.0, 5.4))
        mu = np.clip(p + psi @ par[NTH:], 0, 255)
        uh, ul = (v + 0.5 - mu) / s, (v - 0.5 - mu) / s
        Fh, Fl = sig(uh), sig(ul)
        pr = np.maximum(Fh - Fl, 1e-12)
        f = -np.log(pr).mean()
        if not grad:
            return f
        fh, fl = Fh * (1 - Fh), Fl * (1 - Fl)
        J = np.hstack([phi * ((uh * fh - ul * fl) / pr)[:, None],    # d(-ln p)/d theta
                       psi * ((fh - fl) / (s * pr))[:, None]])       # d(-ln p)/d lambda
        return f, J.mean(0), J.T @ J / len(v)

    par = np.zeros(NTH + NLA + NKA)
    par[0] = np.log(np.abs(e).mean() / 1.4 + 0.5)
    f, g, H = avalia(par)
    for _ in range(iters):
        step = np.linalg.solve(H + 1e-3 * np.diag(np.diag(H) + 1e-9), g)
        t, nf = 1.0, f
        while t > 1e-3:
            nf = avalia(par - t * step, grad=False)
            if nf < f:
                break
            t *= 0.5
        if nf >= f:
            break
        par -= t * step
        f_ant = f
        f, g, H = avalia(par)
        if f_ant - f < 1e-7:
            break
    q = [int(round(x * (1 << QP))) for x in par]
    return q[:NTH], q[NTH:NTH + NLA], lim, q[NTH + NLA:]


def _kap(I, S8, p16, lim, ka):
    """contribuicao dos coeficientes por classe para o centro (inteiros)"""
    cls = _classes(I, S8, lim)
    K = np.asarray(ka, np.int64).reshape(NCL, KT)
    X = _vizinhos(I)[:KT]
    kap = np.zeros_like(p16)
    for k in range(KT):
        kap += K[cls, k] * (16 * X[k] - p16)
    return kap


def _simbolos(I, e, p16, th, la, lim, ka):
    """(inicio, freq) de cada pixel para o rANS, vectorizado"""
    E, S3, S8, SL, SL2, G, nb = _features(I, e)
    kap = _kap(I, S8, p16, lim, ka)
    ks, mu16, _ = _contexto(th, la, _luts(th), E, S3, S8, SL, SL2, G, p16, *nb, kap=kap)
    ks = np.clip(ks, 0, NS - 1)
    mu16 = np.clip(mu16, 0, 255 * 16)
    m, f = mu16 >> 4, mu16 & 15
    cum = _cum()
    v = I.astype(np.int64)
    klo, khi = 256 - m, 512 - m
    base = cum[ks, f, klo]
    D = cum[ks, f, khi] - base
    lo = ((cum[ks, f, v - m + 256] - base) * (T - 256)) // D + v
    hi = ((cum[ks, f, v - m + 257] - base) * (T - 256)) // D + v + 1
    return lo, hi - lo


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
class BellAI:
    """Parametros do modelo (inteiros: th, la, ka em Q12; lim em soma de |e|)."""

    def __init__(self, th: Sequence[int], la: Sequence[int], lim: Sequence[int],
                 ka: Sequence[int]) -> None:
        self.th, self.la, self.lim, self.ka = list(th), list(la), list(lim), list(ka)

    # ---- codificacao
    @staticmethod
    def _entrada(data: bytes, wm: WienerModel):
        I = _grelha(data, wm)
        pint, p16 = _predicao(I, wm)
        return I, I - pint, p16

    @classmethod
    def ajustar(cls, data: bytes, wm: WienerModel, iters: int = 30, amostra: int = 30000,
                seed: int = 0) -> "BellAI":
        """escolhe os parametros que dao o menor total de bits (metodo de Newton
        numa amostra aleatoria de `amostra` pixeis, ate `iters` passos).
        data = bytes da imagem; wm = WienerModel do codec wiener (build_model)."""
        I, e, p16 = cls._entrada(data, wm)
        th, la, lim, ka = _ajusta(I, e, p16, iters=iters, nsamp=amostra, seed=seed)
        return cls(th, la, lim, ka)

    def probabilidades(self, data: bytes, wm: WienerModel) -> Tuple[np.ndarray, np.ndarray]:
        """(inicio, freq), um par por pixel, pela ordem dos bytes da imagem: o valor
        real do pixel ocupa [inicio, inicio + freq) numa escala de 0 a 2^16,
        ou seja P(valor) = freq / 2^16."""
        I, e, p16 = self._entrada(data, wm)
        lo, fr = _simbolos(I, e, p16, self.th, self.la, self.lim, self.ka)
        n = wm.length
        return lo.ravel()[:n], fr.ravel()[:n]

    def bits_por_pixel(self, data: bytes, wm: WienerModel) -> np.ndarray:
        """-log2 P(valor real) de cada pixel"""
        _, fr = self.probabilidades(data, wm)
        return T_BITS - np.log2(fr)

    def bits(self, data: bytes, wm: WienerModel) -> float:
        return float(self.bits_por_pixel(data, wm).sum())

    def parametros(self) -> dict:
        """valores legiveis (divididos por 2^12)"""
        k = 1 << QP
        return {"theta": [t / k for t in self.th], "lambda": [l / k for l in self.la],
                "limites": list(self.lim),
                "kappa": np.array(self.ka).reshape(NCL, KT) / k}

    # ---- cabecalho
    def to_bytes(self) -> bytes:
        out = bytearray()
        for v in self.th + self.la + self.lim + self.ka:
            out += put_int(v)
        return bytes(out)

    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["BellAI", int]:
        vals = []
        for _ in range(NTH + NLA + NRU - 1 + NKA):
            v, offset = get_int(data, offset)
            vals.append(v)
        a, b, c = NTH, NTH + NLA, NTH + NLA + NRU - 1
        return cls(vals[:a], vals[a:b], vals[b:c], vals[c:]), offset

    # ---- descodificacao
    def estado(self, wm: WienerModel) -> "EstadoBellAI":
        return EstadoBellAI(self, wm)


class Distribuicao:
    """Distribuicao de um pixel em inteiros: cdf(v) para v = 0..256, com
    cdf(0) = 0, cdf(256) = 2^16 e cdf(v+1) - cdf(v) >= 1 (P(v) = diferenca / 2^16)."""

    __slots__ = ("cr", "base", "D", "o")
    TT = T - 256

    def __init__(self, cr: List[int], m: int) -> None:
        self.cr = cr
        self.o = 256 - m
        self.base = cr[self.o]
        self.D = cr[512 - m] - self.base

    def __call__(self, v: int) -> int:
        return ((self.cr[v + self.o] - self.base) * self.TT) // self.D + v

    def palpite(self, alvo: int) -> int:
        """valor provavel com cdf(v) <= alvo (procura rapida; o rANS verifica)"""
        return bisect_right(self.cr, self.base + (alvo * self.D) // self.TT,
                            self.o, self.o + 256) - 1 - self.o


class EstadoBellAI:
    """Estado do bellAI durante a descodificacao. Por linha: calcula em numpy
    tudo o que so depende das linhas de cima. Por pixel: junta o que depende
    da linha actual e devolve a Distribuicao."""

    def __init__(self, modelo: BellAI, wm: WienerModel) -> None:
        w, h = wm.width, wm.height
        self.pred = _PreditorPixel(wm)
        self.m = modelo
        th, la = modelo.th, modelo.la
        self.L = _luts(th)
        self.L0, self.L3, self.L4, self.L5 = (self.L[0].tolist(), self.L[3].tolist(),
                                              self.L[4].tolist(), self.L[5].tolist())
        self.la1, self.la5, self.la6 = la[1], la[5], la[6]
        K = np.asarray(modelo.ka, np.int64).reshape(NCL, KT)
        self.K = K
        self.KW, self.KWW, self.KS = K[:, 0].tolist(), K[:, 4].tolist(), K.sum(1).tolist()
        cum = _cum()
        self.tab = [[cum[k, f].tolist() for f in range(NF)] for k in range(NS)]
        self.off = 2 * (1 << QP) + 128
        self.w, self.h = w, h
        self.Er = np.zeros((h, w), np.int64)      # erros com sinal ja descodificados
        self.Ae = np.zeros((h, w), np.int64)      # |erro| limitado a EMAX

    def linha(self, y: int, I: np.ndarray) -> None:
        """prepara a linha y (I tem as linhas 0..y-1 ja descodificadas)"""
        self.pred.linha(y, I)
        w, th, la, lim, K = self.w, self.m.th, self.m.la, self.m.lim, self.K
        z = np.zeros(w, np.int64)
        up = I[y - 1] if y >= 1 else z
        up2 = I[y - 2] if y >= 2 else z
        eN = self.Er[y - 1] if y >= 1 else z
        aN = self.Ae[y - 1] if y >= 1 else z
        aNN = self.Ae[y - 2] if y >= 2 else z
        sh_d = lambda v: np.concatenate(([0], v[:-1]))      # vizinho a esquerda (NW)
        sh_e = lambda v: np.concatenate((v[1:], [0]))       # vizinho a direita (NE)
        NWv, NEv, NNEv = sh_d(up), sh_e(up), sh_e(up2)
        self.Ep = (2 * aN + sh_d(aN) + sh_e(aN) + aNN).tolist()
        self.Gp = (np.abs(up - NWv) + np.abs(up - NEv)).tolist()
        self.NWl = NWv.tolist()
        self.bp = (la[0] + la[2] * eN + la[3] * sh_d(eN) + la[4] * sh_e(eN)).tolist()
        S3 = np.asarray(_box_linha(self.Ae, y, *W3))
        S8 = np.asarray(_box_linha(self.Ae, y, *W8))
        self.zp = (th[0] + self.L[1][S3] + self.L[2][S8]).tolist()
        self.dhp = (np.abs(up - NWv) + np.abs(up - NEv)).tolist()
        self.dvp = (np.abs(up - up2) + np.abs(NEv - NNEv)).tolist()
        ru3 = ((S8 >= lim[0]).astype(np.int64) + (S8 >= lim[1]) + (S8 >= lim[2])) * NDIR
        self.kup = []
        for d in range(NDIR):
            Kc = K[ru3 + d]
            self.kup.append((16 * (Kc[:, 1] * up + Kc[:, 2] * NWv + Kc[:, 3] * NEv
                                   + Kc[:, 5] * up2)).tolist())
        self.ru3 = ru3.tolist()
        self.erow = [0] * w
        self.arow = [0] * w
        self.sl = self.sl2 = 0
        self.y = y

    def pixel(self, x: int, linha_atual: List[int]) -> Tuple[Distribuicao, int]:
        """(distribuicao do pixel x, predicao inteira do Wiener).
        linha_atual: pixeis ja descodificados desta linha."""
        pint, p16 = self.pred.pixel(x, linha_atual)
        erow, arow = self.erow, self.arow
        W = linha_atual[x - 1] if x else 0
        WW = linha_atual[x - 2] if x >= 2 else 0
        eW = erow[x - 1] if x else 0
        aW = arow[x - 1] if x else 0
        aWW = arow[x - 2] if x >= 2 else 0
        eWW = erow[x - 2] if x >= 2 else 0
        eWWW = erow[x - 3] if x >= 3 else 0
        z = (self.zp[x] + self.L0[self.Ep[x] + 2 * aW + aWW] + self.L3[self.sl]
             + self.L4[self.Gp[x] + abs(W - self.NWl[x])] + self.L5[self.sl2])
        ks = (z + self.off) >> 8
        ks = 0 if ks < 0 else NS - 1 if ks >= NS else ks
        dd = (abs(W - self.NWl[x]) + self.dvp[x]) - (abs(W - WW) + self.dhp[x])
        dr = 0 if dd < -DIR_LIM else 1 if dd < DIR_LIM else 2
        c = self.ru3[x] + dr
        kap = self.kup[dr][x] + 16 * (self.KW[c] * W + self.KWW[c] * WW) - p16 * self.KS[c]
        mu16 = p16 + ((16 * (self.bp[x] + self.la1 * eW + self.la5 * eWW + self.la6 * eWWW)
                       + kap + 2048) >> 12)
        mu16 = 0 if mu16 < 0 else 4080 if mu16 > 4080 else mu16
        return Distribuicao(self.tab[ks][mu16 & 15], mu16 >> 4), pint

    def registar(self, x: int, v: int, pint: int) -> None:
        """guarda o erro do pixel x depois de descodificado"""
        ev = v - pint
        a = ev if ev >= 0 else -ev
        if a > EMAX:
            a = EMAX
        self.erow[x] = ev
        self.arow[x] = a
        self.sl += a - (self.arow[x - LEFT] if x >= LEFT else 0)
        self.sl2 += a - (self.arow[x - LEFT2] if x >= LEFT2 else 0)

    def fim_linha(self) -> None:
        self.Er[self.y] = self.erow
        self.Ae[self.y] = self.arow
