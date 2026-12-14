import numpy as np
from scipy import stats

RNG = np.random.default_rng(0)          # semente fixa
K_CTX = 8                               # classes de atividade local
K_LAP = 20                              # valores -K..K no teste G
LAGS = [(0, 1), (1, 0), (1, 1), (1, -1)]
LIMIAR_GANHO = 0.5
LIMIAR_RHO = 0.05
LIMIAR_CTX = 0.1
BITS_COEF = 16


def H_bits(counts):
    c = np.asarray(counts, dtype=np.float64)
    c = c[c > 0]
    t = c.sum()
    p = c / t
    return -np.sum(p * np.log2(p))


def med(A, B, C):
    mx, mn = np.maximum(A, B), np.minimum(A, B)
    return np.where(C >= mx, mn, np.where(C <= mn, mx, A + B - C))
    # Se C >= max{A,B} => W = mn
    # Se C <= min{A,B} => W = mx
    # Se não => W = A+B-C


def H_condicional(e, ctx, K=K_CTX):
    e = e.ravel().astype(np.int64)
    c = ctx.ravel()
    e0 = e - e.min()
    R = e0.max() + 1
    tab = np.bincount(c * R + e0, minlength=K * R).reshape(K, R)
    pc = tab.sum(axis=1) / tab.sum()
    return sum(pc[k] * H_bits(tab[k]) for k in range(K) if tab[k].sum() > 0)


def produtos(e, dy, dx):
    e = (e - e.mean()).astype(np.float64)
    H, W = e.shape
    a = e[dy:, max(dx, 0):W + min(dx, 0)]
    b = e[:H - dy, max(-dx, 0):W - max(dx, 0)]
    return a * b, np.mean(e * e)


def autocorr_ic(e, dy, dx, B=1000, bloco=32):
    P, var = produtos(e, dy, dx)
    nb = P.shape[0] // bloco
    medias = P[:nb * bloco].reshape(nb, -1).mean(axis=1)
    est = np.array([medias[RNG.integers(0, nb, nb)].mean() for _ in range(B)])
    lo, hi = np.percentile(est, [2.5, 97.5])
    return P.mean() / var, lo / var, hi / var


def ajuste_laplace(e):
    e = e.ravel()
    a = np.mean(np.abs(e))
    if a < 1e-12:
        return {"theta": 0.0, "G": np.nan, "p_nominal": np.nan, "perda_bits": 0.0}
    theta = (np.sqrt(1 + a * a) - 1) / a
    cross = -np.log2((1 - theta) / (1 + theta)) - a * np.log2(theta)
    vals = np.arange(-K_LAP, K_LAP + 1)
    p = (1 - theta) / (1 + theta) * theta ** np.abs(vals)
    p_cauda = 1 - p.sum()
    O = np.array([np.sum(e == v) for v in vals] + [np.sum(np.abs(e) > K_LAP)], dtype=np.float64)
    E = e.size * np.append(p, p_cauda)
    m = O > 0
    G = 2 * np.sum(O[m] * np.log(O[m] / E[m]))
    df = len(O) - 2
    return {
        "theta": theta,
        "G": G,
        "p_nominal": stats.chi2.sf(G, df),
        "perda_bits": cross - H_bits(np.unique(e, return_counts=True)[1]),
    }

def recomendar(r):
    if r["ganho"] < LIMIAR_GANHO:
        return "sem predição útil: codificar X com contexto"
    if r["dependente"]:
        return "preditor linear adaptativo (LS) com mais vizinhos"
    if r["dep_ctx"] > LIMIAR_CTX:
        return "preditor fixo + contexto de atividade"
    return "preditor fixo, ordem zero"
