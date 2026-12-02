"""Testes não paramétricos para o estudo da fonte (dev.tiff).

Unidade de análise: a PÁGINA (n = 32). Os píxeis de uma mesma imagem são
fortemente dependentes (ver I(X1;X2) e o teste de autocorrelação em
`analiseResidual`), por isso os p-valores ao nível do píxel seriam inválidos.
Cada página contribui com UM valor por métrica (H1, Hcond, ganho, ...).

Correspondência com a árvore de decisão:
    emparelhado,   2 grupos  -> wilcoxon_emparelhado   (signed-rank)
    emparelhado,  >2 grupos  -> friedman_com_posthoc   (+ Nemenyi / Wilcoxon-Holm)
    independente,  2 grupos  -> mann_whitney
    independente, >2 grupos  -> kruskal_com_dunn       (+ Dunn-Holm)
Extras: spearman_kendall (associação) e justificar_nao_parametrico (normalidade).

Só depende de numpy, scipy e pandas.
"""
import itertools

import numpy as np
import pandas as pd
from scipy import stats

from Analysis.classes import RNG

ALPHA = 0.05


# ---------------------------------------------------------------------------
# Utilitários
# ---------------------------------------------------------------------------
def holm(pvalores):
    """Correção de Holm-Bonferroni (controla o FWER). Devolve p-valores ajustados."""
    p = np.asarray(pvalores, dtype=np.float64)
    m = p.size
    ordem = np.argsort(p)
    ajust = np.empty(m)
    max_acum = 0.0
    for rank, i in enumerate(ordem):
        max_acum = max(max_acum, (m - rank) * p[i])
        ajust[i] = min(1.0, max_acum)
    return ajust


def _bootstrap_ic(estatistica, n, B=5000, alpha=ALPHA, rng=RNG):
    """IC percentílico por bootstrap sobre os índices das páginas."""
    est = np.array([estatistica(rng.integers(0, n, n)) for _ in range(B)])
    return tuple(np.percentile(est, [100 * alpha / 2, 100 * (1 - alpha / 2)]))


def hodges_lehmann(d):
    """Pseudomediana: mediana das médias de Walsh. Estimador robusto do desvio."""
    d = np.asarray(d, dtype=np.float64)
    i, j = np.triu_indices(d.size)
    return float(np.median((d[i] + d[j]) / 2))


# ---------------------------------------------------------------------------
# 0. Justificação: porque não paramétrico?
# ---------------------------------------------------------------------------
def justificar_nao_parametrico(amostras, alpha=ALPHA):
    """Shapiro-Wilk a cada amostra (para o emparelhado: a amostra é a DIFERENÇA).

    amostras: dict {nome: array}. Se rejeitar a normalidade (p < alpha) ou
    houver outliers fortes (|assimetria| elevada), usa-se o teste não paramétrico.
    Com n = 32 o Shapiro-Wilk tem poder razoável, mas não o uses para "provar"
    normalidade: não rejeitar não é o mesmo que ser normal.
    """
    linhas = []
    for nome, x in amostras.items():
        x = np.asarray(x, dtype=np.float64)
        x = x[np.isfinite(x)]
        W, p = stats.shapiro(x)
        linhas.append({"amostra": nome, "n": x.size, "W": W, "p_shapiro": p,
                       "assimetria": stats.skew(x), "curtose_exc": stats.kurtosis(x),
                       "normal": bool(p >= alpha)})
    return pd.DataFrame(linhas)


# ---------------------------------------------------------------------------
# 1. Emparelhado, 2 grupos: Wilcoxon signed-rank
# ---------------------------------------------------------------------------
def wilcoxon_emparelhado(x, y=None, alternativa="two-sided", B=5000, rng=RNG):
    """Wilcoxon signed-rank sobre d = x - y (ou sobre x, se y for None).

    Hipótese nula: a distribuição de d é simétrica em torno de 0.
    Devolve estatística, p-valor, tamanho do efeito (correlação bisserial
    emparelhada, em [-1, 1]), pseudomediana de Hodges-Lehmann e o seu IC95%.

    Pressupostos: pares independentes entre si (páginas diferentes) e
    diferenças simétricas (não precisam de ser normais).
    """
    x = np.asarray(x, dtype=np.float64)
    d = x if y is None else x - np.asarray(y, dtype=np.float64)
    d = d[np.isfinite(d)]
    nz = d[d != 0]                                    # zeros não têm sinal
    res = stats.wilcoxon(d, alternative=alternativa, zero_method="wilcox",
                         method="auto")
    ranks = stats.rankdata(np.abs(nz))
    soma_pos, soma_neg = ranks[nz > 0].sum(), ranks[nz < 0].sum()
    r_bis = (soma_pos - soma_neg) / ranks.sum() if ranks.size else np.nan
    lo, hi = _bootstrap_ic(lambda idx: hodges_lehmann(d[idx]), d.size, B=B, rng=rng)
    return {"teste": "Wilcoxon signed-rank", "n": int(d.size), "n_zeros": int(d.size - nz.size),
            "estatistica": float(res.statistic), "p_valor": float(res.pvalue),
            "alternativa": alternativa, "r_bisserial": float(r_bis),
            "mediana_d": float(np.median(d)), "HL": hodges_lehmann(d),
            "HL_ic95": (float(lo), float(hi)),
            "positivos": int((d > 0).sum()), "negativos": int((d < 0).sum())}


def sinais(x, y=None, alternativa="two-sided"):
    """Teste dos sinais (mais fraco que Wilcoxon, mas sem exigir simetria)."""
    x = np.asarray(x, dtype=np.float64)
    d = x if y is None else x - np.asarray(y, dtype=np.float64)
    pos, neg = int((d > 0).sum()), int((d < 0).sum())
    r = stats.binomtest(pos, pos + neg, 0.5, alternative=alternativa)
    return {"teste": "sinais", "positivos": pos, "negativos": neg,
            "p_valor": float(r.pvalue)}


# ---------------------------------------------------------------------------
# 2. Emparelhado, >2 grupos: Friedman (+ post-hoc)
# ---------------------------------------------------------------------------
def friedman_com_posthoc(matriz, rotulos=None, alpha=ALPHA):
    """Friedman para uma matriz (páginas x tratamentos), ex.: Hpred (32 x modos).

    Cada linha (página) é um bloco; ordena-se dentro da linha, o que remove a
    diferença de nível entre páginas (uma sintética com H~3 não domina).
    Devolve o teste global, W de Kendall (efeito, 0 a 1), ranks médios e dois
    post-hoc: Nemenyi (todos contra todos, a partir dos ranks) e
    Wilcoxon par a par com Holm (mais potente, recomendado).
    """
    M = np.asarray(matriz, dtype=np.float64)
    n, k = M.shape
    rotulos = [str(i) for i in range(k)] if rotulos is None else list(rotulos)
    glob = stats.friedmanchisquare(*[M[:, j] for j in range(k)])
    W = glob.statistic / (n * (k - 1))
    ranks = np.apply_along_axis(stats.rankdata, 1, M)       # 1 = menor entropia
    rank_medio = ranks.mean(axis=0)

    # Nemenyi: |Ri - Rj| / sqrt(k(k+1)/(6n)) ~ q(k, inf)/sqrt(2)
    erro = np.sqrt(k * (k + 1) / (6 * n))
    nem = pd.DataFrame(np.nan, index=rotulos, columns=rotulos)
    for i, j in itertools.combinations(range(k), 2):
        q = abs(rank_medio[i] - rank_medio[j]) / erro * np.sqrt(2)
        nem.iloc[i, j] = nem.iloc[j, i] = stats.studentized_range.sf(q, k, np.inf)

    pares, ps = [], []
    for i, j in itertools.combinations(range(k), 2):
        d = M[:, i] - M[:, j]
        p = 1.0 if np.all(d == 0) else stats.wilcoxon(d).pvalue
        pares.append((rotulos[i], rotulos[j], float(np.median(d))))
        ps.append(p)
    wh = pd.DataFrame(pares, columns=["A", "B", "mediana(A-B)"])
    wh["p"] = ps
    wh["p_holm"] = holm(ps)
    wh["significativo"] = wh["p_holm"] < alpha

    return {"teste": "Friedman", "n": n, "k": k, "chi2": float(glob.statistic),
            "p_valor": float(glob.pvalue), "W_kendall": float(W),
            "rank_medio": pd.Series(rank_medio, index=rotulos).sort_values(),
            "nemenyi": nem, "wilcoxon_holm": wh}


# ---------------------------------------------------------------------------
# 3. Independente, 2 grupos: Mann-Whitney U
# ---------------------------------------------------------------------------
def mann_whitney(x, y, alternativa="two-sided"):
    """Mann-Whitney U (equivalente ao Wilcoxon rank-sum).

    H0: P(X > Y) = P(Y > X) (dominância estocástica). Só se interpreta como
    "diferença de medianas" se as duas distribuições tiverem a mesma forma.
    Efeito: CLES = P(X > Y) + P(X = Y)/2 e r bisserial = 2*CLES - 1 (= delta de Cliff).
    """
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    x, y = x[np.isfinite(x)], y[np.isfinite(y)]
    res = stats.mannwhitneyu(x, y, alternative=alternativa, method="auto")
    cles = res.statistic / (x.size * y.size)
    return {"teste": "Mann-Whitney U", "n1": int(x.size), "n2": int(y.size),
            "U": float(res.statistic), "p_valor": float(res.pvalue),
            "alternativa": alternativa, "CLES": float(cles),
            "r_bisserial": float(2 * cles - 1),
            "mediana1": float(np.median(x)), "mediana2": float(np.median(y))}


def ks_duas_amostras(x, y):
    """Kolmogorov-Smirnov: sensível a QUALQUER diferença de distribuição (forma,
    dispersão, localização). Complementa o Mann-Whitney, que é sobretudo sobre localização."""
    r = stats.ks_2samp(x, y)
    return {"teste": "KS 2 amostras", "D": float(r.statistic), "p_valor": float(r.pvalue)}


# ---------------------------------------------------------------------------
# 4. Independente, >2 grupos: Kruskal-Wallis (+ Dunn)
# ---------------------------------------------------------------------------
def kruskal_com_dunn(valores, grupos, alpha=ALPHA, min_grupo=2):
    """Kruskal-Wallis e post-hoc de Dunn com correção de Holm.

    valores: métrica por página. grupos: rótulo do grupo por página.
    Grupos com menos de `min_grupo` páginas são excluídos (um grupo com 1
    página não diz nada sobre a distribuição do grupo).
    Efeito: epsilon^2 = H/(n-1).
    """
    df = pd.DataFrame({"v": np.asarray(valores, dtype=np.float64),
                       "g": np.asarray(grupos)}).dropna()
    cont = df["g"].value_counts()
    df = df[df["g"].isin(cont[cont >= min_grupo].index)]
    nomes = sorted(df["g"].unique(), key=str)
    amostras = [df.loc[df["g"] == g, "v"].to_numpy() for g in nomes]
    if len(nomes) < 3:
        raise ValueError("Kruskal-Wallis pede >= 3 grupos; com 2 usa mann_whitney.")
    glob = stats.kruskal(*amostras)
    N = len(df)
    eps2 = glob.statistic / (N - 1)

    # Dunn com correção de empates
    rk = stats.rankdata(df["v"].to_numpy())
    df = df.assign(r=rk)
    _, t = np.unique(rk, return_counts=True)
    termo_emp = (t ** 3 - t).sum() / (12 * (N - 1))
    var0 = N * (N + 1) / 12 - termo_emp
    rm = df.groupby("g")["r"].mean()
    n_g = df.groupby("g")["r"].size()
    pares, ps = [], []
    for a, b in itertools.combinations(nomes, 2):
        se = np.sqrt(var0 * (1 / n_g[a] + 1 / n_g[b]))
        z = (rm[a] - rm[b]) / se
        pares.append((a, b, float(np.median(df.loc[df["g"] == a, "v"])),
                      float(np.median(df.loc[df["g"] == b, "v"])), float(z)))
        ps.append(2 * stats.norm.sf(abs(z)))
    dunn = pd.DataFrame(pares, columns=["A", "B", "mediana_A", "mediana_B", "z"])
    dunn["p"] = ps
    dunn["p_holm"] = holm(ps)
    dunn["significativo"] = dunn["p_holm"] < alpha

    resumo = df.groupby("g")["v"].agg(n="size", mediana="median",
                                      q1=lambda s: s.quantile(.25),
                                      q3=lambda s: s.quantile(.75))
    return {"teste": "Kruskal-Wallis", "N": N, "k": len(nomes), "H": float(glob.statistic),
            "p_valor": float(glob.pvalue), "epsilon2": float(eps2),
            "resumo_grupos": resumo, "dunn_holm": dunn}


# ---------------------------------------------------------------------------
# 5. Associação (extra): Spearman e Kendall
# ---------------------------------------------------------------------------
def spearman_kendall(x, y):
    """Correlação de postos entre duas métricas por página (ex.: I(X1;X2) vs ganho)."""
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    rs = stats.spearmanr(x, y)
    kt = stats.kendalltau(x, y)
    return {"spearman_rho": float(rs.statistic), "p_spearman": float(rs.pvalue),
            "kendall_tau": float(kt.statistic), "p_kendall": float(kt.pvalue)}


# ---------------------------------------------------------------------------
# Apresentação
# ---------------------------------------------------------------------------
def tabela_resumo(resultados):
    """Junta resultados simples (dict nome -> dict de um teste) numa tabela com p ajustado (Holm)."""
    linhas = [{"comparação": nome, "teste": r["teste"], "p_valor": r["p_valor"],
               "efeito": r.get("r_bisserial", r.get("W_kendall", r.get("epsilon2", np.nan)))}
              for nome, r in resultados.items()]
    tab = pd.DataFrame(linhas)
    tab["p_holm"] = holm(tab["p_valor"].to_numpy())
    tab["rejeita_H0"] = tab["p_holm"] < ALPHA
    return tab
