import math
import numpy as np
import matplotlib.pyplot as plt
from Analysis import classes 


class Graphing:
    """Gráficos do estudo.

    Os métodos recebem apenas dados já calculados (arrays, contagens, matrizes,
    imagens carregadas) e só desenham. Cada método devolve a figura.
    """

    COR_PRINCIPAL = "tab:blue"
    COR_RESIDUOS = "tab:orange"
    COR_MUTUA = "tab:green"
    LARGURA_BARRA = 0.38

    def __init__(self, mostrar=True, pasta_saida=None, dpi=120):
        self.mostrar = mostrar
        self.pasta_saida = pasta_saida
        self.dpi = dpi

    def _finalizar(self, fig, nome=None):
        fig.tight_layout()
        if self.pasta_saida is not None and nome is not None:
            fig.savefig(f"{self.pasta_saida}/{nome}.png", dpi=self.dpi)
        if self.mostrar:
            plt.show()
            return None
        return fig

    def grade_imagens(self, imagens, linhas=4, titulo=None, cmap="gray", nome=None):
        """Grelha das imagens (arrays 2D já carregados), com o índice da página no título."""
        n = len(imagens)
        colunas = math.ceil(n / linhas)
        fig, eixos = plt.subplots(linhas, colunas, figsize=(17, 8), dpi=150, squeeze=False)
        eixos = eixos.ravel()
        for i, (ax, im) in enumerate(zip(eixos, imagens)):
            ax.imshow(im, cmap=cmap)
            ax.set_title(f"Página {i}", fontsize=8)
            ax.axis("off")
        for ax in eixos[n:]:
            ax.axis("off")
        if titulo:
            fig.suptitle(titulo)
        return self._finalizar(fig, nome)

    def metadados(self, contagens, colunas=3, nome=None):
        """contagens: dict {campo: (valores, nº de páginas)}, já calculado com np.unique."""
        campos = list(contagens)
        linhas = math.ceil(len(campos) / colunas)
        fig, eixos = plt.subplots(linhas, colunas, figsize=(17, 5 * linhas), squeeze=False)
        eixos = eixos.ravel()
        for ax, campo in zip(eixos, campos):
            valores, n = contagens[campo]
            b = ax.bar(np.asarray(valores).astype(str), n, color=self.COR_PRINCIPAL)
            ax.bar_label(b, fontsize=8)
            ax.set_title(campo)
            ax.set_ylabel("nº de páginas")
            ax.tick_params(axis="x", rotation=45)
        return self._finalizar(fig, nome)


    def barras_com_media(self, x, y, media, titulo, xlabel, ylabel, figsize=(11, 4),
                         referencias=(), rotulos_barras=("Coluna 1", "Coluna 2"),
                         cor_secundaria=None, largura=0.35, nome=None):
        """Barras de y com a média (já calculada) como linha horizontal.
        Se len(y) == 2 * len(x), desenha duas barras lado a lado por posição em x.
        referencias: lista de (valor, rótulo, cor, estilo) para linhas extra, ex.: 8 bits."""
        x_arr = np.arange(len(x))
        fig, ax = plt.subplots(figsize=figsize)

        if y.size == 2 * x.size:
            y1 = y[0::2]  # [a, c, e]
            y2 = y[1::2]  # [b, d, f]
            ax.bar(x_arr - largura / 2, y1, width=largura,
                   color=self.COR_PRINCIPAL, label=rotulos_barras[0])
            ax.bar(x_arr + largura / 2, y2, width=largura,
                   color=cor_secundaria or self.COR_PRINCIPAL,
                   alpha=1.0 if cor_secundaria else 0.55,
                   label=rotulos_barras[1])
        else:
            ax.bar(x_arr, y, color=self.COR_PRINCIPAL)

        ax.axhline(media, color="red", ls="--", label=f"média: {media:06.3f}")
        for valor, rotulo, cor, estilo in referencias:
            ax.axhline(valor, color=cor, ls=estilo, label=rotulo)

        ax.set_title(titulo)
        ax.set_xlabel(xlabel)
        ax.set_ylabel(ylabel)
        ax.set_xticks(x_arr, x)
        ax.legend()
        return self._finalizar(fig, nome)

    def dependencia_vizinhos(self, paginas, H1, Hcond, nome=None):
        """Duas barras por página: H(X) e H(X2|X1)."""
        fig, ax = plt.subplots(figsize=(12, 4))
        l = self.LARGURA_BARRA
        ax.bar(paginas - l / 2, H1, l, label="H(X)  (sem contexto)")
        ax.bar(paginas + l / 2, Hcond, l, label="H(X2|X1)  (conhecendo o píxel à esquerda)")
        ax.set_xlabel("Página (fonte)")
        ax.set_ylabel("H(X) em bits/píxel")
        ax.set_title("Dependência entre píxeis vizinhos: o contexto reduz a entropia")
        ax.set_xticks(paginas)
        ax.legend()
        return self._finalizar(fig, nome)

    def informacao_mutua(self, paginas, Imut, nome=None):
        fig, ax = plt.subplots(figsize=(12, 3.5))
        ax.bar(paginas, Imut, color=self.COR_MUTUA)
        ax.set_xlabel("Página (fonte)")
        ax.set_ylabel("I(X1;X2) [bits]")
        ax.set_title("Informação mútua entre píxeis vizinhos (0 = independentes)")
        ax.set_xticks(paginas)
        return self._finalizar(fig, nome)

    def mapa_predicao(self, Hpred, rotulos_modos, paginas, nome=None):
        """Hpred: matriz (páginas × modos). No gráfico, linhas = modos e colunas = páginas."""
        fig, ax = plt.subplots(figsize=(12, 6))
        im = ax.imshow(Hpred.T, aspect="auto", cmap="viridis")
        fig.colorbar(im, ax=ax, label="Entropia dos resíduos [bits/píxel]")
        ax.set_yticks(range(len(rotulos_modos)))
        ax.set_yticklabels(rotulos_modos)
        ax.set_xticks(paginas)
        ax.set_xlabel("Página (fonte)")
        ax.set_title("Entropia dos resíduos por modo de predição")
        return self._finalizar(fig, nome)

    def ganho_predicao(self, paginas, H1, Hmelhor, melhor_modo, nome=None):
        """H(X) e entropia dos resíduos do melhor modo; o número sobre a barra é o modo."""
        fig, ax = plt.subplots(figsize=(12, 4))
        l = self.LARGURA_BARRA
        ax.bar(paginas - l / 2, H1, l, label="H(X) sem predição")
        ax.bar(paginas + l / 2, Hmelhor, l, label="Resíduos (melhor modo)")
        for p, h, m in zip(paginas, Hmelhor, melhor_modo):
            ax.text(p + l / 2, h + 0.1, str(m), ha="center", fontsize=8)
        ax.set_xlabel("Página (fonte)")
        ax.set_ylabel("bits/píxel")
        ax.set_title("Ganho da predição (número = melhor modo)")
        ax.set_xticks(paginas)
        ax.legend()
        return self._finalizar(fig, nome)

    def contagem_melhor_modo(self, modos, contagens, nome=None):
        """modos: rótulos dos modos (ex.: 1..7); contagens: nº de páginas em que cada um é o melhor."""
        fig, ax = plt.subplots(figsize=(7, 3.5))
        b = ax.bar(modos, contagens)
        ax.bar_label(b, fontsize=8)
        ax.set_xticks(modos)
        ax.set_xlabel("Modo de predição")
        ax.set_ylabel("nº de páginas em que é o melhor")
        ax.set_title("Melhor modo por fonte")
        return self._finalizar(fig, nome)

    def histogramas_pixel_residuo(self, contagens_pixeis, valores_residuos, contagens_residuos,
                                  titulo_pixeis, titulo_residuos, nome=None):
        """Histograma dos píxeis originais (esq.) e dos resíduos (dir.), ambos já contados."""
        fig, (esq, dir_) = plt.subplots(1, 2, figsize=(12, 4))
        esq.bar(np.arange(len(contagens_pixeis)), contagens_pixeis, width=1.0,
                color=self.COR_PRINCIPAL)
        esq.set_title(titulo_pixeis)
        dir_.bar(valores_residuos, contagens_residuos, width=1.0, color=self.COR_RESIDUOS)
        dir_.set_title(titulo_residuos)
        for ax in (esq, dir_):
            ax.set_xlabel("valor")
            ax.set_ylabel("contagem")
        return self._finalizar(fig, nome)

    def dispersao_algoritmo(self, H1, Hmelhor, Imut, paginas, limite=8.2, nome=None):
        """Cada ponto é uma página. Abaixo da diagonal, a predição ajuda."""
        fig, ax = plt.subplots(figsize=(7, 6))
        sc = ax.scatter(H1, Hmelhor, c=Imut, cmap="plasma", s=60)
        fig.colorbar(sc, ax=ax, label="I(X1;X2) [bits]")
        ax.plot([0, limite], [0, limite], "k--", label="sem ganho (y = x)")
        for p, x, y in zip(paginas, H1, Hmelhor):
            ax.annotate(str(p), (x, y), textcoords="offset points", xytext=(4, 4), fontsize=8)
        ax.set_xlabel("H(X) sem predição [bits/píxel]")
        ax.set_ylabel("Entropia dos resíduos (melhor modo)")
        ax.set_title("Cada ponto = uma fonte; abaixo da diagonal = predição ajuda")
        ax.legend()
        return self._finalizar(fig, nome)