"""
Ruido -- preditor de Wiener + modelo parametrico do ruido + rANS.

Recebe a imagem CRUA (nao os residuos): o preditor e o `WienerModel` da
framework (mesmos taps, mesmos coeficientes Q, mesmo cabecalho). O que muda
e a codificacao do erro: em vez de LZMA, cada pixel v e codificado com uma
logistica discretizada cujo centro mu e escala s dependem do que ja foi
descodificado:

    p      = sum_i c_i I(vizinho_i) / 2^Q                 (predicao Wiener, fracionaria)
    e      = I - clip(round(p), 0, 255)                   (erro, como no codec wiener)
    log s  = th0 + th1 ln(1+E) + th2 ln(1+M3) + th3 ln(1+M8) + th4 ln(1+ML) + th5 ln(1+G)
    mu     = p + la0 + la1 eW + la2 eN + la3 eNW + la4 eNE

    E  = 2|eW| + 2|eN| + |eNW| + |eNE| + |eWW| + |eNN|
    M3 = media de |e| nas linhas y-3..y-1, colunas x-3..x+3
    M8 = media de |e| nas linhas y-8..y-1, colunas x-8..x+8
    ML = media de |e| nos 6 pixeis a esquerda
    G  = |W-NW| + |N-NW| + |N-NE|

    P(v) = [F((v+1/2-mu)/s) - F((v-1/2-mu)/s)] / [F((255.5-mu)/s) - F((-0.5-mu)/s)],
    F(z) = 1/(1+exp(-z)),   v em {0..255}

Os 11 parametros (th, la) sao ajustados pelo codificador (minimo de bits) e
vao no cabecalho: forward adaptive, como os coeficientes do wiener.

Tudo o que o descodificador calcula e aritmetica inteira (tabelas de consulta,
s e mu quantizados a 1/16, renormalizacao a [0,255] em inteiros). As tabelas
sao construidas com numpy a partir dos inteiros do cabecalho; mesma versao de
numpy -> mesmas tabelas.

Modo automatico: se wiener -> LZMA2 der menos bytes (imagens com copias
exactas, que so um dicionario apanha), guarda-se esse em vez do modelo.

Formato do modelo:
    <WienerModel.to_bytes()>
    byte  modo (0 = modelo de ruido + rANS, 1 = residuos wiener + LZMA2 raw)
    modo 0: 6 x int th (Q12), 5 x int la (Q12)   (zig-zag + LEB128)
    modo 1: byte preset LZMA
"""

from __future__ import annotations

import lzma
from bisect import bisect_right
from typing import List, Sequence, Tuple

import numpy as np

from .base import BaseCodec, BaseModel, get_int, put_int
from .wiener import Q_DEFAULT, WienerModel

QP = 12                      # virgula fixa dos parametros do ruido
T_BITS = 16                  # precisao do rANS
T = 1 << T_BITS
RANS_L = 1 << 23
NS = 120                     # escalas: log s = -2 + k/16, k = 0..119
NF = 16                      # centro em passos de 1/16
W3, W8, LEFT = (3, 3), (8, 8), 6
N3 = W3[0] * (2 * W3[1] + 1)
N8 = W8[0] * (2 * W8[1] + 1)
EMAX = 255
PRESET_DEFAULT = 6
MODO_MODELO, MODO_LZMA = 0, 1
NTH, NLA = 6, 5


# ---------------------------------------------------------------------------
# utilitarios de grelha (0 fora da imagem)
# ---------------------------------------------------------------------------
def _shift(a: np.ndarray, dy: int, dx: int) -> np.ndarray:
    """a[y-dy, x-dx]"""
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


def _left(z: np.ndarray) -> np.ndarray:
    c = np.pad(z, ((0, 0), (LEFT + 1, 0))).cumsum(1)
    x = np.arange(z.shape[1])
    return c[:, x + LEFT] - c[:, x]


# ---------------------------------------------------------------------------
# predicao wiener (vectorizada no codificador, escalar no descodificador)
# ---------------------------------------------------------------------------
def _med(a: int, b: int, c: int) -> int:
    mx, mn = (a, b) if a > b else (b, a)
    return mn if c >= mx else mx if c <= mn else a + b - c


def _predicao(I: np.ndarray, wm: WienerModel):
    """(pred_int, pred16): predicao inteira (como o codec wiener) e em 1/16"""
    h, w = I.shape
    q = wm.q
    y0, x0, x1 = wm.limites()
    A = I.astype(np.int64)
    acc = np.zeros_like(A)
    for c, (dy, dx) in zip(wm.coefs, wm.taps):
        acc += c * _shift(A, -dy, -dx)
    zone = np.zeros((h, w), bool)
    zone[y0:, x0:x1] = True
    Wn, Nn, NWn = _shift(A, 0, 1), _shift(A, 1, 0), _shift(A, 1, 1)
    mx, mn = np.maximum(Wn, Nn), np.minimum(Wn, Nn)
    med = np.where(NWn >= mx, mn, np.where(NWn <= mn, mx, Wn + Nn - NWn))
    meio = 1 << (q - 1) if q else 0
    pint = np.clip(np.where(zone, (acc + meio) >> q, med), 0, 255)
    sh = q - 4
    p16 = (acc + (1 << (sh - 1))) >> sh if sh > 0 else acc << (-sh)
    p16 = np.where(zone, p16, med << 4)
    return pint, p16


def _features(I: np.ndarray, e: np.ndarray):
    ae = np.minimum(np.abs(e), EMAX)
    s = lambda dy, dx: _shift(ae, dy, dx)
    E = 2 * s(0, 1) + 2 * s(1, 0) + s(1, 1) + s(1, -1) + s(0, 2) + s(2, 0)
    A = I.astype(np.int64)
    W_, N_, NW_, NE_ = _shift(A, 0, 1), _shift(A, 1, 0), _shift(A, 1, 1), _shift(A, 1, -1)
    G = np.abs(W_ - NW_) + np.abs(N_ - NW_) + np.abs(N_ - NE_)
    nb = [_shift(e, 0, 1), _shift(e, 1, 0), _shift(e, 1, 1), _shift(e, 1, -1)]
    return E, _box_acima(ae, *W3), _box_acima(ae, *W8), _left(ae), G, nb


# ---------------------------------------------------------------------------
# tabelas (iguais nos dois sentidos)
# ---------------------------------------------------------------------------
def _luts(th: Sequence[int]):
    def lut(t, n, amax):
        return np.round(t * np.log1p(np.arange(amax + 1) / n)).astype(np.int64)
    return (lut(th[1], 1.0, 8 * EMAX), lut(th[2], N3, N3 * EMAX),
            lut(th[3], N8, N8 * EMAX), lut(th[4], LEFT, LEFT * EMAX),
            lut(th[5], 1.0, 3 * 255))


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


def _contexto(th, la, L, E, S3, S8, SL, G, p16, eW, eN, eNW, eNE):
    """(k_s, m, f): escala quantizada, parte inteira e fracionaria do centro.
    Aritmetica inteira; serve para escalares e arrays numpy."""
    z = th[0] + L[0][E] + L[1][S3] + L[2][S8] + L[3][SL] + L[4][G]
    ks = (z + 2 * (1 << QP) + 128) >> 8
    b = la[0] + la[1] * eW + la[2] * eN + la[3] * eNW + la[4] * eNE
    mu16 = p16 + ((b + 128) >> 8)
    return ks, mu16, None


def _inicio(cum_row, m: int, v):
    """frequencia cumulativa renormalizada a v em {0..256} (inteiros)"""
    klo = 256 - m
    base = cum_row[klo]
    D = cum_row[512 - m] - base
    return ((cum_row[v - m + 256] - base) * (T - 256)) // D + v


# ---------------------------------------------------------------------------
# ajuste (so no codificador)
# ---------------------------------------------------------------------------
def _ajusta(I, e, p16, iters=30, nsamp=40000, seed=0):
    """Maxima verosimilhanca dos 11 parametros (= minimo de bits) numa amostra
    de pixeis. Metodo de Newton com a aproximacao BHHH da Hessiana
    (H ~ J^T J, J = gradientes por pixel), amortecimento Levenberg-Marquardt e
    procura em linha. Converge em ~10-20 passos."""
    E, S3, S8, SL, G, nb = _features(I, e)
    n = I.size
    phi = np.stack([np.ones(n), np.log1p(E.ravel()), np.log1p(S3.ravel() / N3),
                    np.log1p(S8.ravel() / N8), np.log1p(SL.ravel() / LEFT),
                    np.log1p(G.ravel())], 1)
    psi = np.stack([np.ones(n)] + [x.ravel().astype(float) for x in nb], 1)
    v = I.ravel().astype(float)
    p = p16.ravel() / 16.0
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

    par = np.zeros(NTH + NLA)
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
    return q[:NTH], q[NTH:]


def _simbolos(I, e, p16, th, la):
    """(inicio, freq) de cada pixel, vectorizado"""
    E, S3, S8, SL, G, nb = _features(I, e)
    ks, mu16, _ = _contexto(th, la, _luts(th), E, S3, S8, SL, G, p16, *nb)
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


def _rans_encode(starts: List[int], freqs: List[int]) -> bytes:
    out = bytearray()
    x = RANS_L
    for c, f in zip(reversed(starts), reversed(freqs)):
        xmax = ((RANS_L >> T_BITS) << 8) * f
        while x >= xmax:
            out.append(x & 0xFF)
            x >>= 8
        x = ((x // f) << T_BITS) + (x % f) + c
    for _ in range(4):
        out.append(x & 0xFF)
        x >>= 8
    out.reverse()
    return bytes(out)


# ---------------------------------------------------------------------------
# modelo e codec
# ---------------------------------------------------------------------------
class RuidoModel(BaseModel):
    """WienerModel + modo + parametros do modelo de ruido."""

    __slots__ = ("wm", "modo", "th", "la", "preset")

    def __init__(self, wm: WienerModel, modo: int, th=None, la=None,
                 preset: int = PRESET_DEFAULT) -> None:
        self.wm = wm
        self.modo = modo
        self.th = list(th or [0] * NTH)
        self.la = list(la or [0] * NLA)
        self.preset = preset

    @property
    def length(self) -> int:
        return self.wm.length

    def grelha(self, data: bytes) -> np.ndarray:
        w, h = self.wm.width, self.wm.height
        buf = np.zeros(w * h, np.uint8)
        buf[:self.length] = np.frombuffer(data[:self.length], np.uint8)
        return buf.reshape(h, w)

    @classmethod
    def from_data(cls, data: bytes, width: int | None = None, q: int = Q_DEFAULT,
                  taps=None, period="auto", preset: int = PRESET_DEFAULT,
                  mode: str = "auto", **params) -> "RuidoModel":
        wm = WienerModel.from_data(data, width=width, q=q, taps=taps, period=period)
        if not len(data) or mode == "lzma":
            return cls(wm, MODO_LZMA, preset=preset)
        m = cls(wm, MODO_MODELO, preset=preset)
        I = m.grelha(data)
        pint, p16 = _predicao(I, wm)
        e = I.astype(np.int64) - pint
        m.th, m.la = _ajusta(I, e, p16)
        if mode == "auto":
            _, fr = _simbolos(I, e, p16, m.th, m.la)
            est = -np.log2(fr.ravel()[:m.length] / T).sum() / 8 + 4 + 2 * (NTH + NLA)
            res = ((e.ravel()[:m.length]) & 0xFF).astype(np.uint8).tobytes()
            lz = len(lzma.compress(res, format=lzma.FORMAT_RAW,
                                   filters=[{"id": lzma.FILTER_LZMA2, "preset": preset}]))
            if lz + 1 < est:
                return cls(wm, MODO_LZMA, preset=preset)
        return m

    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["RuidoModel", int]:
        wm, offset = WienerModel.parse(data, offset)
        modo = data[offset]
        offset += 1
        if modo == MODO_LZMA:
            return cls(wm, modo, preset=data[offset]), offset + 1
        vals = []
        for _ in range(NTH + NLA):
            val, offset = get_int(data, offset)
            vals.append(val)
        return cls(wm, modo, vals[:NTH], vals[NTH:]), offset

    def to_bytes(self) -> bytes:
        out = bytearray(self.wm.to_bytes())
        out.append(self.modo)
        if self.modo == MODO_LZMA:
            out.append(self.preset)
        else:
            for val in self.th + self.la:
                out += put_int(val)
        return bytes(out)

    def filters(self):
        return [{"id": lzma.FILTER_LZMA2, "preset": self.preset}]


class RuidoCodec(BaseCodec):
    """Wiener + modelo parametrico do ruido + rANS (ou wiener + LZMA2 se ganhar).
    Usar sobre a imagem crua: pipeline [ruido] em vez de [wiener, lzma]."""

    name = "ruido"
    codec_id = 40            # trocar se colidir com outro codec
    model_cls = RuidoModel

    def __init__(self, width: int | None = None, q: int = Q_DEFAULT, taps=None,
                 period="auto", preset: int = PRESET_DEFAULT, mode: str = "auto",
                 **params) -> None:
        super().__init__(width=width, q=q, taps=taps, period=period,
                         preset=preset, mode=mode, **params)

    def encode_payload(self, data: bytes, model: RuidoModel) -> bytes:
        n = model.length
        if n == 0:
            return b""
        I = model.grelha(data)
        pint, p16 = _predicao(I, model.wm)
        e = I.astype(np.int64) - pint
        if model.modo == MODO_LZMA:
            res = (e.ravel()[:n] & 0xFF).astype(np.uint8).tobytes()
            return lzma.compress(res, format=lzma.FORMAT_RAW, filters=model.filters())
        lo, fr = _simbolos(I, e, p16, model.th, model.la)
        return _rans_encode(lo.ravel()[:n].tolist(), fr.ravel()[:n].tolist())

    def decode_payload(self, payload: bytes, model: RuidoModel) -> bytes:
        """Sequencial por pixel (o pixel depende do da esquerda), mas tudo o que
        so depende das linhas de cima e calculado em numpy, uma linha de cada vez."""
        n = model.length
        if n == 0:
            return b""
        wm = model.wm
        w, h, q = wm.width, wm.height, wm.q
        y0, x0, x1 = wm.limites()
        meio = 1 << (q - 1) if q else 0
        sh = q - 4
        rnd16 = 1 << (sh - 1) if sh > 0 else 0
        taps_up = [(c, dy, dx) for c, (dy, dx) in zip(wm.coefs, wm.taps) if dy < 0]
        taps_row = [(c, dx) for c, (dy, dx) in zip(wm.coefs, wm.taps) if dy == 0]
        lz = model.modo == MODO_LZMA
        if lz:
            res = lzma.decompress(payload, format=lzma.FORMAT_RAW, filters=model.filters())
        else:
            th, la = model.th, model.la
            L0, L1, L2, L3, L4 = _luts(th)
            L0, L3, L4 = L0.tolist(), L3.tolist(), L4.tolist()
            la1 = la[1]
            cum = _cum()
            tab = [[cum[k, f].tolist() for f in range(NF)] for k in range(NS)]
            x = int.from_bytes(payload[:4], "big")
            pos = 4
            TT = T - 256
            mask = T - 1
            off = 2 * (1 << QP) + 128
        I = np.zeros((h, w), np.int64)      # pixeis ja descodificados
        Er = np.zeros((h, w), np.int64)     # erros com sinal
        Ae = np.zeros((h, w), np.int64)     # |erro| limitado a EMAX
        zone_cols = np.arange(w)
        k = 0
        for y in range(h):
            if k >= n:
                break
            # ---------------- parte vectorizada: so linhas acima ----------------
            up = I[y - 1] if y >= 1 else np.zeros(w, np.int64)
            in_zone = y >= y0
            if in_zone and x1 > x0:
                accup = np.zeros(w, np.int64)
                xs = slice(x0, x1)
                for c, dy, dx in taps_up:
                    accup[xs] += c * I[y + dy, x0 + dx:x1 + dx]
                accup = accup.tolist()
            if not lz:
                eN = Er[y - 1] if y >= 1 else np.zeros(w, np.int64)
                aN = Ae[y - 1] if y >= 1 else np.zeros(w, np.int64)
                aNN = Ae[y - 2] if y >= 2 else np.zeros(w, np.int64)
                eNW = np.concatenate(([0], eN[:-1])); eNE = np.concatenate((eN[1:], [0]))
                aNW = np.concatenate(([0], aN[:-1])); aNE = np.concatenate((aN[1:], [0]))
                NWv = np.concatenate(([0], up[:-1])); NEv = np.concatenate((up[1:], [0]))
                Ep = (2 * aN + aNW + aNE + aNN).tolist()
                Gp = (np.abs(up - NWv) + np.abs(up - NEv)).tolist()
                NWl = NWv.tolist()
                bp = (la[0] + la[2] * eN + la[3] * eNW + la[4] * eNE).tolist()
                S3 = np.asarray(_box_linha(Ae, y, *W3))
                S8 = np.asarray(_box_linha(Ae, y, *W8))
                zp = (th[0] + L1[S3] + L2[S8]).tolist()
            upl = up.tolist()
            row = [0] * w
            erow = [0] * w
            arow = [0] * w
            sl = 0
            # ---------------- parte sequencial: depende do pixel a esquerda -------
            for xx in range(w):
                if k >= n:
                    break
                W_ = row[xx - 1] if xx else 0
                if in_zone and x0 <= xx < x1:
                    acc = accup[xx]
                    for c, dx in taps_row:
                        acc += c * row[xx + dx]
                    pint = (acc + meio) >> q
                    p16 = (acc + rnd16) >> sh if sh > 0 else acc << (-sh)
                else:
                    b_ = upl[xx]
                    c_ = upl[xx - 1] if xx else 0
                    mx, mn = (W_, b_) if W_ > b_ else (b_, W_)
                    pint = mn if c_ >= mx else mx if c_ <= mn else W_ + b_ - c_
                    p16 = pint << 4
                if pint < 0:
                    pint = 0
                elif pint > 255:
                    pint = 255
                if lz:
                    v = (res[k] + pint) & 0xFF
                else:
                    eW = erow[xx - 1] if xx else 0
                    aW = arow[xx - 1] if xx else 0
                    aWW = arow[xx - 2] if xx >= 2 else 0
                    z = (zp[xx] + L0[Ep[xx] + 2 * aW + aWW] + L3[sl]
                         + L4[Gp[xx] + abs(W_ - NWl[xx])])
                    ks = (z + off) >> 8
                    ks = 0 if ks < 0 else NS - 1 if ks >= NS else ks
                    mu16 = p16 + ((bp[xx] + la1 * eW + 128) >> 8)
                    mu16 = 0 if mu16 < 0 else 4080 if mu16 > 4080 else mu16
                    m = mu16 >> 4
                    cr = tab[ks][mu16 & 15]
                    base = cr[256 - m]
                    D = cr[512 - m] - base
                    o = 256 - m
                    slot = x & mask
                    # palpite com bisect (em C) sobre a tabela base; o ciclo
                    # abaixo garante o resultado exacto mesmo se o palpite falhar
                    g = bisect_right(cr, base + (slot * D) // TT, o, o + 256) - 1 - o
                    lo_v = g - 2 if g > 2 else 0
                    hi_v = g + 3 if g < 253 else 256
                    if ((cr[lo_v + o] - base) * TT) // D + lo_v > slot:
                        lo_v = 0
                    if hi_v < 256 and ((cr[hi_v + o] - base) * TT) // D + hi_v <= slot:
                        hi_v = 256
                    while hi_v - lo_v > 1:
                        mid = (lo_v + hi_v) >> 1
                        if ((cr[mid + o] - base) * TT) // D + mid <= slot:
                            lo_v = mid
                        else:
                            hi_v = mid
                    v = lo_v
                    c0 = ((cr[v + o] - base) * TT) // D + v
                    fr = ((cr[v + 1 + o] - base) * TT) // D + v + 1 - c0
                    x = fr * (x >> T_BITS) + slot - c0
                    while x < RANS_L:
                        x = (x << 8) | payload[pos]
                        pos += 1
                row[xx] = v
                ev = v - pint
                erow[xx] = ev
                if not lz:
                    a = ev if ev >= 0 else -ev
                    if a > EMAX:
                        a = EMAX
                    arow[xx] = a
                    sl += a - (arow[xx - LEFT] if xx >= LEFT else 0)
                k += 1
            I[y] = row
            Er[y] = erow
            Ae[y] = arow
        return I.ravel()[:n].astype(np.uint8).tobytes()
