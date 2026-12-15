import numpy as np
import pandas as pd
from Analysis.classes import *
from Analysis.Image import Image
from tifffile import TiffFile

class ImageGroup:
    """Conjunto de imagens (Image) com operações sobre o conjunto."""

    def __init__(self, images):
        assert isinstance(images, list), "images tem de ser uma lista"
        self.images = [im if isinstance(im, Image) else Image(im, pagina=i)  ## garantir consistência de tipos
                       for i, im in enumerate(images)]

    @staticmethod
    def loadImages(filename):
        with TiffFile(filename) as t:
            return [p.asarray() for p in t.pages]

    @classmethod
    def loadData(cls, filename):
        return cls(cls.loadImages(filename))

    def __len__(self):
        return len(self.images)

    def __iter__(self):
        return iter(self.images)

    def __getitem__(self, i):
        if isinstance(i, slice):
            return type(self)(self.images[i])
        return self.images[i]

    def aplicar(self, funcao):
        """Aplica uma função a cada imagem e devolve a lista de resultados."""
        return ImageGroup([funcao(im) for im in self.images])

    def formas(self):
        return [im.shape for im in self.images]

    def entropias(self):
        """H(X) de cada página, em bits por píxel."""
        return np.array([im.entropia() for im in self.images])

    def bps(self):
        return self.aplicar(lambda im: im.bps())

    @staticmethod
    def lerMetadados(filename):
        """Lê só as tags de cada página. Devolve um dicionário de arrays."""
        def nome(valor):
            return getattr(valor, "name", str(valor))

        with TiffFile(filename) as t:
            paginas = list(t.pages)
        largura = np.array([p.imagewidth for p in paginas], dtype=np.int64)
        altura = np.array([p.imagelength for p in paginas], dtype=np.int64)
        return {
            "pagina": np.arange(len(paginas)),
            "largura": largura,
            "altura": altura,
            "area": largura * altura,
            "bits": np.array([p.bitspersample for p in paginas], dtype=np.int64),
            "samples": np.array([p.samplesperpixel for p in paginas], dtype=np.int64),
            "compressao": np.array([nome(p.compression) for p in paginas]),
            "planar": np.array([nome(p.planarconfig) for p in paginas]),
            "rows_per_strip": np.array([p.rowsperstrip for p in paginas], dtype=np.int64),
            "photometric": np.array([nome(p.photometric) for p in paginas]),
        }

    def entropiaBlocos(self, n):
        """H(X1..Xn) de cada página, em bits por bloco."""
        return np.array([im.entropia_blocos(n) for im in self.images])

    def analiseResidual(self, bits_coef=None, lags=None):
        """Diagnóstico preditivo por página. Devolve um dicionário com a tabela
        e as matrizes para os gráficos."""
        bits_coef = BITS_COEF if bits_coef is None else bits_coef
        lags = LAGS if lags is None else lags
        H1 = self.entropias()
        H2 = self.entropiaBlocos(2)

        Hpred, linhas = [], []
        for im in self.images:
            X, _ = im.vizinhos()
            N = X.size
            H0 = H_bits(np.unique(X, return_counts=True)[1])

            # Preditores fixos (0 a 8); custo de 3 bits para indicar o modo
            Hm = np.array([H_bits(np.unique(im.residuo(m), return_counts=True)[1])
                           for m in range(9)])
            Hpred.append(Hm)
            m_fix = 1 + int(np.argmin(Hm[1:]))
            fixo_liq = Hm[m_fix] + 3 / N

            # LS: 7 coeficientes de bits_coef bits cada
            e_ls, _, r2 = im.residuo_ls()
            ls_liq = H_bits(np.unique(e_ls, return_counts=True)[1]) + 7 * bits_coef / N

            usa_ls = ls_liq < fixo_liq
            e = e_ls if usa_ls else im.residuo(m_fix)
            H_pred = min(fixo_liq, ls_liq)

            rho, lo, hi = [], [], []
            for dy, dx in lags:
                r_, l_, h_ = autocorr_ic(e, dy, dx)
                rho.append(r_); lo.append(l_); hi.append(h_)
            rho, lo, hi = map(np.array, (rho, lo, hi))
            dependente = bool(((np.abs(rho) > LIMIAR_RHO) & ((lo > 0) | (hi < 0))).any())

            He = H_bits(np.unique(e, return_counts=True)[1])
            dep_ctx = He - H_condicional(e, im.contexto())
            lap = ajuste_laplace(e)

            linhas.append({
                "pagina": im.pagina, "N": N, "H0": H0,
                "modo_fixo": m_fix, "usa_ls": usa_ls,
                "H_fixo_liq": fixo_liq, "H_ls_liq": ls_liq,
                "R2_ls": r2, "ganho": H0 - H_pred,
                "rho_max": np.abs(rho).max(), "dependente": dependente,
                "dep_ctx": dep_ctx,
                "theta": lap["theta"], "G": lap["G"],
                "p_nominal": lap["p_nominal"], "perda_laplace": lap["perda_bits"],
            })

        tab = pd.DataFrame(linhas)
        tab["recomendacao"] = tab.apply(recomendar, axis=1)
        tab["bem_predita"] = (tab["ganho"] >= LIMIAR_GANHO) & (~tab["dependente"])

        Hpred = np.array(Hpred)                        # (páginas, 9)
        Hmelhor = Hpred[:, 1:].min(axis=1)
        melhor_modo = Hpred[:, 1:].argmin(axis=1) + 1
        return {"tabela": tab, "H1": H1, "H2": H2,
                "Hpred": Hpred, "Hmelhor": Hmelhor, "melhor_modo": melhor_modo}

    def resumoEntrePaginas(self, tab, B=10_000):
        """Proporção de páginas bem preditas, ganho médio com IC e testes com Holm."""
        n = len(tab)
        k = int(tab["bem_predita"].sum())
        ic_w = proportion_confint(k, n, alpha=0.05, method="wilson")
        g = tab["ganho"].to_numpy()
        boot = np.array([g[RNG.integers(0, n, n)].mean() for _ in range(B)])
        dif = (tab["H_fixo_liq"] - tab["H_ls_liq"]).to_numpy()
        _, p_g = stats.wilcoxon(g, alternative="greater")
        _, p_l = stats.wilcoxon(dif, alternative="greater")
        p_holm = multipletests([p_g, p_l], method="holm")[1]
        return {"n": n, "k": k, "ic_wilson": ic_w,
                "ganho_medio": g.mean(), "ic_ganho": np.percentile(boot, [2.5, 97.5]),
                "p_ganho": p_g, "p_ganho_holm": p_holm[0],
                "p_ls": p_l, "p_ls_holm": p_holm[1]}

    def estudoFonte(self):
        """Quantidades da fonte, sem preditores: H(X), H(X1,X2), H(X2|X1), I(X1;X2)."""
        H1 = self.entropias()
        H2 = self.entropiaBlocos(2)
        Hcond = H2 - H1
        Imut = H1 - Hcond
        return {"H1": H1, "H2": H2, "Hcond": Hcond, "Imut": Imut}

    def __array__(self, dtype=None):
        a = np.asarray([np.asarray(im) for im in self.images])
        return a.astype(dtype) if dtype is not None else a

    def __truediv__(self, other):
        return np.asarray(self, float) / np.asarray(other, float)

    def __rtruediv__(self, other):
        return np.asarray(other, float) / np.asarray(self, float)

    def __mul__(self, other):
        return np.asarray(self) * np.asarray(other)

    __rmul__ = __mul__