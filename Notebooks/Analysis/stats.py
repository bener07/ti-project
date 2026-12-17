"""
Testes estatisticos sobre streams de bytes.

Uso minimo:

    from losslesscodecs.stats import analisar, relatorio

    res = analisar(stream)          # dict com todos os testes
    print(relatorio(stream))        # o mesmo em texto

Testes incluidos
----------------
Parametricos (assumem forma da distribuicao):
    shapiro         Shapiro-Wilk (normalidade)
    jarque_bera     assimetria + curtose (normalidade)
    chi2_normal     qui-quadrado contra Normal(mu, sigma) ajustada
    chi2_laplace    qui-quadrado contra Laplace(m, b) ajustada
    chi2_uniforme   qui-quadrado contra uniforme nos 256 simbolos
    ajuste          log-verosimilhanca e AIC de Normal vs Laplace

Nao parametricos (nao assumem forma):
    ks_normal       Kolmogorov-Smirnov contra a Normal ajustada
    ks_laplace      Kolmogorov-Smirnov contra a Laplace ajustada
    runs            Wald-Wolfowitz (independencia da sequencia)
    wilcoxon        postos com sinal (mediana = 0)
    sinais          teste dos sinais (binomial, mediana = 0)
    spearman_lag1   correlacao de postos entre x[i] e x[i+1]
    ljung_box       autocorrelacao conjunta ate h desfasamentos

Duas amostras (comparar dois codecs):
    comparar(a, b)  Mann-Whitney, KS de 2 amostras, Mood, Levene

Convencao de sinal
------------------
Residuos preditivos sao guardados como (x - pred) & 0xFF. Para os testes de
forma (Normal/Laplace) e preciso o valor com sinal: v -> v se v < 128,
senao v - 256. E o que `signed=True` (omissao) faz. Para `chi2_uniforme` e
indiferente: o mapeamento e uma bijeccao.

Avisos honestos
---------------
* Com n grande (>10k) qualquer teste de forma rejeita tudo: p -> 0 mesmo com
  desvios minusculos. Olha para o *tamanho do efeito* (D do KS, AIC, G de
  Laplace), nao para o p.
* Bytes sao discretos e limitados a [0,255]: a normalidade e falsa a priori.
  Os testes servem para comparar *quao perto* se esta, nao para decidir.
* KS com parametros estimados da propria amostra e anti-conservador (o p
  real e maior que o reportado). O qui-quadrado desconta os 2 parametros
  nos graus de liberdade, por isso e mais honesto aqui.
* Passa so o payload, nao a stream completa: o cabecalho sao bytes de
  estrutura, nao da fonte (ver `encode_payload` em vez de `encode`).
"""

from __future__ import annotations

from typing import Callable, Dict, Iterable, Sequence

import numpy as np
from scipy import stats as _ss

__all__ = [
    "como_array", "descritivas", "analisar", "relatorio", "tabela", "comparar",
    "shapiro", "jarque_bera", "chi2_normal", "chi2_laplace", "chi2_uniforme",
    "ajuste_normal_laplace", "ks_normal", "ks_laplace", "runs", "wilcoxon",
    "sinais", "spearman_lag1", "ljung_box",
]

MAX_SHAPIRO = 5000          # acima disto o teste e inutil (e a scipy avisa)
MIN_ESPERADO = 5            # celulas com E < 5 sao fundidas no qui-quadrado


# ---------------------------------------------------------------------------
# entrada
# ---------------------------------------------------------------------------
def como_array(stream, signed: bool = True) -> np.ndarray:
    """Stream de bytes -> array de inteiros.

    `signed=True` interpreta os bytes como complemento para 2 em 8 bits
    (-128..127), que e a convencao dos residuos preditivos.
    """
    if isinstance(stream, (bytes, bytearray, memoryview)):
        x = np.frombuffer(stream, dtype=np.uint8)
    else:
        x = np.ascontiguousarray(stream, dtype=np.uint8).ravel()
    return x.astype(np.int16) - 256 * (x >= 128) if signed else x.astype(np.int16)


def _res(nome: str, stat: float, p: float, **extra) -> dict:
    out = {"teste": nome, "estatistica": float(stat), "p": float(p)}
    out.update(extra)
    return out


def _vazio(nome: str, nota: str = "amostra insuficiente") -> dict:
    return {"teste": nome, "estatistica": float("nan"), "p": float("nan"), "nota": nota}


# ---------------------------------------------------------------------------
# descritivas
# ---------------------------------------------------------------------------
def descritivas(x: np.ndarray) -> dict:
    """Momentos, dispersao robusta e entropia de ordem 0."""
    n = x.size
    if n == 0:
        return {"n": 0}
    vals, counts = np.unique(x, return_counts=True)
    p = counts / n
    mediana = float(np.median(x))
    constante = bool(x.max() == x.min())
    return {
        "n": int(n),
        "media": float(x.mean()),
        "desvio": float(x.std(ddof=1)) if n > 1 else 0.0,
        "mediana": mediana,
        "mad": float(np.mean(np.abs(x - mediana))),     # escala MLE da Laplace
        "min": int(x.min()),
        "max": int(x.max()),
        "assimetria": float(_ss.skew(x)) if (n > 2 and not constante) else float("nan"),
        "curtose": float(_ss.kurtosis(x)) if (n > 3 and not constante) else float("nan"),
        "simbolos": int(vals.size),
        "entropia": float(-(p * np.log2(p)).sum() + 0.0),
    }


# ---------------------------------------------------------------------------
# qui-quadrado para dados discretos
# ---------------------------------------------------------------------------
def _funde(obs: np.ndarray, esp: np.ndarray, minimo: int = MIN_ESPERADO):
    """Funde celulas vizinhas ate todas terem esperado >= minimo.

    Varre da esquerda para a direita e fecha uma celula assim que o esperado
    acumulado chega a `minimo`; o resto final e somado a ultima celula.
    """
    o_out: list[float] = []
    e_out: list[float] = []
    co = ce = 0.0
    for o, e in zip(np.asarray(obs, float), np.asarray(esp, float)):
        co += float(o)
        ce += float(e)
        if ce >= minimo:
            o_out.append(co)
            e_out.append(ce)
            co = ce = 0.0
    if ce > 0 or co > 0:
        if o_out:
            o_out[-1] += co
            e_out[-1] += ce
        else:
            o_out.append(co)
            e_out.append(ce)
    return np.array(o_out, float), np.array(e_out, float)


def _chi2_discreto(x: np.ndarray, cdf: Callable[[np.ndarray], np.ndarray],
                   n_params: int, nome: str) -> dict:
    """Qui-quadrado de ajuste com correccao de continuidade.

    P(X = v) = F(v + 0.5) - F(v - 0.5); a massa das caudas e somada aos
    extremos. `n_params` sao os parametros estimados da amostra (descontados
    aos graus de liberdade).
    """
    n = x.size
    if n < 20:
        return _vazio(nome)
    lo, hi = int(x.min()), int(x.max())
    vals = np.arange(lo, hi + 1)
    obs = np.bincount(x - lo, minlength=vals.size).astype(float)
    p = cdf(vals + 0.5) - cdf(vals - 0.5)
    p[0] += cdf(np.array([lo - 0.5]))[0]              # cauda esquerda
    p[-1] += 1.0 - cdf(np.array([hi + 0.5]))[0]       # cauda direita
    esp = p * n
    obs, esp = _funde(obs, esp)
    esp *= obs.sum() / esp.sum()                      # renormaliza apos fusao
    gl = len(esp) - 1 - n_params
    if gl < 1:
        return _vazio(nome, "graus de liberdade insuficientes")
    stat = float(((obs - esp) ** 2 / esp).sum())
    return _res(nome, stat, _ss.chi2.sf(stat, gl), gl=gl, celulas=len(esp))


def chi2_normal(x: np.ndarray) -> dict:
    """Qui-quadrado contra Normal(media, desvio) ajustada a amostra."""
    if x.size < 20:
        return _vazio("chi2_normal")
    mu, sd = float(x.mean()), float(x.std(ddof=0))
    if sd == 0:
        return _vazio("chi2_normal", "variancia nula")
    return _chi2_discreto(x, lambda v: _ss.norm.cdf(v, mu, sd), 2, "chi2_normal")


def chi2_laplace(x: np.ndarray) -> dict:
    """Qui-quadrado contra Laplace(mediana, desvio absoluto medio)."""
    if x.size < 20:
        return _vazio("chi2_laplace")
    m = float(np.median(x))
    b = float(np.mean(np.abs(x - m)))
    if b == 0:
        return _vazio("chi2_laplace", "escala nula")
    return _chi2_discreto(x, lambda v: _ss.laplace.cdf(v, m, b), 2, "chi2_laplace")


def chi2_uniforme(x: np.ndarray, k: int = 256) -> dict:
    """Qui-quadrado contra uniforme nos k simbolos (gl = k - 1).

    E o teste util numa stream *comprimida*: se nao rejeita, nao sobrou
    redundancia de ordem 0 para espremer.
    """
    n = x.size
    if n < k:
        return _vazio("chi2_uniforme", f"n < {k}")
    obs = np.bincount((x.astype(np.int32) & 0xFF), minlength=k).astype(float)
    esp = np.full(k, n / k)
    stat = float(((obs - esp) ** 2 / esp).sum())
    return _res("chi2_uniforme", stat, _ss.chi2.sf(stat, k - 1), gl=k - 1,
                razao_esperado=float(n / k))


# ---------------------------------------------------------------------------
# parametricos de normalidade
# ---------------------------------------------------------------------------
def shapiro(x: np.ndarray, max_n: int = MAX_SHAPIRO, seed: int = 0) -> dict:
    """Shapiro-Wilk. Acima de `max_n` usa uma subamostra (seed fixa)."""
    n = x.size
    if n < 3:
        return _vazio("shapiro")
    if x.std() == 0:
        return _vazio("shapiro", "variancia nula")
    amostra = x
    if n > max_n:
        idx = np.random.default_rng(seed).choice(n, max_n, replace=False)
        amostra = x[np.sort(idx)]
    w, p = _ss.shapiro(amostra.astype(float))
    return _res("shapiro", w, p, n_usado=int(amostra.size),
                subamostrado=bool(n > max_n))


def jarque_bera(x: np.ndarray) -> dict:
    """Jarque-Bera: normalidade via assimetria e curtose."""
    if x.size < 8:
        return _vazio("jarque_bera")
    stat, p = _ss.jarque_bera(x.astype(float))
    return _res("jarque_bera", stat, p, gl=2)


def ajuste_normal_laplace(x: np.ndarray) -> dict:
    """Compara Normal vs Laplace por log-verosimilhanca e AIC.

    `melhor` e a familia com AIC menor; `delta_aic` e a vantagem dela.
    Para residuos preditivos espera-se Laplace.
    """
    n = x.size
    if n < 8:
        return {"teste": "ajuste", "nota": "amostra insuficiente"}
    xf = x.astype(float)
    mu, sd = xf.mean(), xf.std(ddof=0)
    m = np.median(xf)
    b = np.mean(np.abs(xf - m))
    if sd == 0 or b == 0:
        return {"teste": "ajuste", "nota": "dispersao nula"}
    ll_n = float(_ss.norm.logpdf(xf, mu, sd).sum())
    ll_l = float(_ss.laplace.logpdf(xf, m, b).sum())
    aic_n, aic_l = 4 - 2 * ll_n, 4 - 2 * ll_l
    return {
        "teste": "ajuste",
        "ll_normal": ll_n, "ll_laplace": ll_l,
        "aic_normal": aic_n, "aic_laplace": aic_l,
        "melhor": "laplace" if aic_l < aic_n else "normal",
        "delta_aic": float(abs(aic_n - aic_l)),
        "mu": float(mu), "sigma": float(sd), "m": float(m), "b": float(b),
    }


# ---------------------------------------------------------------------------
# nao parametricos
# ---------------------------------------------------------------------------
def ks_normal(x: np.ndarray) -> dict:
    """KS contra a Normal ajustada (anti-conservador: p real e maior)."""
    if x.size < 8:
        return _vazio("ks_normal")
    mu, sd = float(x.mean()), float(x.std(ddof=0))
    if sd == 0:
        return _vazio("ks_normal", "variancia nula")
    d, p = _ss.kstest(x.astype(float), _ss.norm(loc=mu, scale=sd).cdf)
    return _res("ks_normal", d, p)


def ks_laplace(x: np.ndarray) -> dict:
    """KS contra a Laplace ajustada (anti-conservador: p real e maior)."""
    if x.size < 8:
        return _vazio("ks_laplace")
    m = float(np.median(x))
    b = float(np.mean(np.abs(x - m)))
    if b == 0:
        return _vazio("ks_laplace", "escala nula")
    d, p = _ss.kstest(x.astype(float), _ss.laplace(loc=m, scale=b).cdf)
    return _res("ks_laplace", d, p)


def runs(x: np.ndarray) -> dict:
    """Wald-Wolfowitz: a sequencia acima/abaixo da mediana e aleatoria?

    Rejeitar = ha estrutura por ordem (os vizinhos sabem uns dos outros).
    """
    if x.size < 20:
        return _vazio("runs")
    med = np.median(x)
    s = x[x != med]
    if s.size < 20:
        return _vazio("runs", "demasiados empates com a mediana")
    acima = s > med
    n1 = int(acima.sum())
    n2 = int(acima.size - n1)
    if n1 == 0 or n2 == 0:
        return _vazio("runs", "um unico lado")
    r = int(1 + np.count_nonzero(acima[1:] != acima[:-1]))
    n = n1 + n2
    mu = 2 * n1 * n2 / n + 1
    var = 2 * n1 * n2 * (2 * n1 * n2 - n) / (n * n * (n - 1))
    if var <= 0:
        return _vazio("runs", "variancia nula")
    z = (r - mu) / np.sqrt(var)
    return _res("runs", z, 2 * _ss.norm.sf(abs(z)), corridas=r,
                esperado=float(mu), n_acima=n1, n_abaixo=n2)


def wilcoxon(x: np.ndarray, mediana: float = 0.0) -> dict:
    """Postos com sinal: a mediana e `mediana`? (simetria dos residuos)"""
    d = x.astype(float) - mediana
    d = d[d != 0]
    if d.size < 10:
        return _vazio("wilcoxon")
    stat, p = _ss.wilcoxon(d, alternative="two-sided")
    return _res("wilcoxon", stat, p, n_usado=int(d.size))


def sinais(x: np.ndarray, mediana: float = 0.0) -> dict:
    """Teste dos sinais (binomial exacto). Mais robusto que o Wilcoxon."""
    pos = int(np.count_nonzero(x > mediana))
    neg = int(np.count_nonzero(x < mediana))
    n = pos + neg
    if n < 10:
        return _vazio("sinais")
    p = float(_ss.binomtest(pos, n, 0.5).pvalue)
    return _res("sinais", pos / n, p, positivos=pos, negativos=neg,
                empates=int(x.size - n))


def spearman_lag1(x: np.ndarray) -> dict:
    """Correlacao de postos entre x[i] e x[i+1] (dependencia serial)."""
    if x.size < 20:
        return _vazio("spearman_lag1")
    if x.max() == x.min():
        return _vazio("spearman_lag1", "amostra constante")
    rho, p = _ss.spearmanr(x[:-1], x[1:])
    return _res("spearman_lag1", rho, p)


def ljung_box(x: np.ndarray, h: int = 10) -> dict:
    """Ljung-Box: autocorrelacao conjunta ate ao desfasamento h."""
    n = x.size
    if n < 4 * h:
        return _vazio("ljung_box")
    xf = x.astype(float) - x.mean()
    denom = float((xf * xf).sum())
    if denom == 0:
        return _vazio("ljung_box", "variancia nula")
    rho = np.array([float((xf[k:] * xf[:-k]).sum()) / denom for k in range(1, h + 1)])
    stat = float(n * (n + 2) * np.sum(rho ** 2 / (n - np.arange(1, h + 1))))
    return _res("ljung_box", stat, _ss.chi2.sf(stat, h), gl=h,
                rho_max=float(np.abs(rho).max()))


# ---------------------------------------------------------------------------
# duas amostras
# ---------------------------------------------------------------------------
def comparar(a, b, signed: bool = True) -> Dict[str, dict]:
    """Compara duas streams (ex.: saidas de dois codecs).

    Mann-Whitney e KS comparam a localizacao/forma; Mood e Levene comparam
    a dispersao.
    """
    xa, xb = como_array(a, signed), como_array(b, signed)
    if xa.size < 10 or xb.size < 10:
        return {"nota": "amostras insuficientes"}
    u, pu = _ss.mannwhitneyu(xa, xb, alternative="two-sided")
    d, pd = _ss.ks_2samp(xa, xb)
    z, pz = _ss.mood(xa, xb)
    w, pw = _ss.levene(xa.astype(float), xb.astype(float))
    return {
        "mannwhitney": _res("mannwhitney", u, pu),
        "ks_2amostras": _res("ks_2amostras", d, pd),
        "mood": _res("mood", z, pz),
        "levene": _res("levene", w, pw),
        "entropias": (descritivas(xa)["entropia"], descritivas(xb)["entropia"]),
    }


# ---------------------------------------------------------------------------
# API principal
# ---------------------------------------------------------------------------
def analisar(stream, signed: bool = True, h: int = 10) -> Dict[str, dict]:
    """Stream de bytes -> todos os testes, num dicionario."""
    x = como_array(stream, signed)
    if x.size == 0:
        return {"descritivas": {"n": 0}, "parametricos": {}, "ajuste": {},
                "nao_parametricos": {}}
    return {
        "descritivas": descritivas(x),
        "parametricos": {
            "shapiro": shapiro(x),
            "jarque_bera": jarque_bera(x),
            "chi2_normal": chi2_normal(x),
            "chi2_laplace": chi2_laplace(x),
            "chi2_uniforme": chi2_uniforme(x),
        },
        "ajuste": ajuste_normal_laplace(x),
        "nao_parametricos": {
            "ks_normal": ks_normal(x),
            "ks_laplace": ks_laplace(x),
            "runs": runs(x),
            "wilcoxon": wilcoxon(x),
            "sinais": sinais(x),
            "spearman_lag1": spearman_lag1(x),
            "ljung_box": ljung_box(x, h),
        },
    }


def tabela(stream, signed: bool = True, h: int = 10):
    """Igual a `analisar`, mas como DataFrame (precisa de pandas)."""
    import pandas as pd
    res = analisar(stream, signed, h)
    linhas = []
    for grupo in ("parametricos", "nao_parametricos"):
        for nome, r in res[grupo].items():
            linhas.append({"grupo": grupo, "teste": nome,
                           "estatistica": r.get("estatistica"), "p": r.get("p"),
                           "nota": r.get("nota", "")})
    return pd.DataFrame(linhas)


def relatorio(stream, signed: bool = True, h: int = 10, alfa: float = 0.05) -> str:
    """Versao em texto de `analisar`."""
    res = analisar(stream, signed, h)
    d = res["descritivas"]
    if not d.get("n"):
        return "stream vazia"
    out = [
        f"n = {d['n']}  simbolos = {d['simbolos']}  H0 = {d['entropia']:.4f} bits",
        f"media = {d['media']:.3f}  desvio = {d['desvio']:.3f}  "
        f"mediana = {d['mediana']:.1f}  mad = {d['mad']:.3f}",
        f"assimetria = {d['assimetria']:.3f}  curtose = {d['curtose']:.3f}  "
        f"intervalo = [{d['min']}, {d['max']}]",
        "",
        f"{'teste':<16}{'estatistica':>14}{'p':>12}  decisao (alfa={alfa:.2f})",
        "-" * 60,
    ]
    for grupo, titulo in (("parametricos", "PARAMETRICOS"),
                          ("nao_parametricos", "NAO PARAMETRICOS")):
        out.append(titulo)
        for nome, r in res[grupo].items():
            p = r.get("p", float("nan"))
            if np.isnan(p):
                dec = r.get("nota", "sem dados")
                out.append(f"  {nome:<14}{'-':>14}{'-':>12}  {dec}")
            else:
                dec = "rejeita" if p < alfa else "nao rejeita"
                out.append(f"  {nome:<14}{r['estatistica']:>14.4f}{p:>12.3g}  {dec}")
    a = res["ajuste"]
    if "melhor" in a:
        out += ["", f"ajuste: melhor = {a['melhor']}  dAIC = {a['delta_aic']:.1f}  "
                    f"(normal mu={a['mu']:.2f} sigma={a['sigma']:.2f} | "
                    f"laplace m={a['m']:.2f} b={a['b']:.2f})"]
    if d["n"] > 10000:
        out += ["", "nota: n > 10000 -- os p valores rejeitam quase sempre. "
                    "Usa D do KS, dAIC e a entropia para medir o desvio."]
    return "\n".join(out)