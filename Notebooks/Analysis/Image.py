import numpy as np
from Analysis.classes import *
from tifffile import TiffFile

class Image(np.ndarray):
    """
    Array numpy de píxeis (1D ou 2D) com métodos de análise.
    Operações do numpy devolvem Image e o atributo `pagina` acompanha as views.
    """

    def __new__(cls, array, pagina=None):
        obj = np.asarray(array).view(cls)
        obj.pagina = pagina
        return obj

    def __array_finalize__(self, obj):
        # Chamado em views, fatias e resultados de operações
        self.pagina = getattr(obj, "pagina", None)

    def histograma(self, K=256):
        """Contagens de cada valor de píxel, de 0 a K-1."""
        return np.bincount(np.asarray(self).ravel().astype(np.intp), minlength=K)

    def entropia(self):
        """Entropia de 1.ª ordem H(X) em bits por píxel."""
        return H_bits(self.histograma())

    def chave_blocos(self, n, verbose=False):
        """Transforma cada bloco de n valores consecutivos ao longo do último eixo
        num número único. Os blocos nunca passam para a linha seguinte.
        Serve só para contar quantas vezes cada bloco aparece."""
        assert 1 <= n <= 8, "uint64 só guarda 8 valores de 8 bits sem overflow"
        a = np.asarray(self).astype(np.uint64)
        if a.ndim not in (1, 2):
            raise ValueError("a imagem tem de ter 1 ou 2 dimensões")
        if a.shape[-1] < n:
            raise ValueError(f"o último eixo ({a.shape[-1]}) é menor que n ({n})")

        nj = a.shape[-1] - n + 1              # janelas por linha (ou no vetor)
        if verbose:
            print(f"Número de janelas: {nj}\nShape da entrada: {a.shape}")

        chave = np.zeros(a.shape[:-1] + (nj,), dtype=np.uint64)
        for k in range(n):
            chave = (chave << np.uint64(8)) | a[..., k:k + nj]
        return chave.ravel()

    def entropia_blocos(self, n):
        """H(X1, ..., Xn) em bits por bloco de n píxeis (não dividido por n)."""
        _, counts = np.unique(self.chave_blocos(n), return_counts=True)
        return H_bits(counts)

    def vizinhos(self):
        """X e os seis vizinhos causais, todos na mesma grelha.
        Devolve X (H-2, W-3) e v (H-2, W-3, 6) com v = W, N, NW, NE, WW, NN."""
        x = np.asarray(self).astype(np.int64)
        X = x[2:, 2:-1]
        v = np.stack([
            x[2:, 1:-2],     # W  : esquerda
            x[1:-1, 2:-1],   # N  : cima
            x[1:-1, 1:-2],   # NW : diagonal superior esquerda
            x[1:-1, 3:],     # NE : diagonal superior direita
            x[2:, :-3],      # WW : dois à esquerda
            x[:-2, 2:-1],    # NN : dois acima
        ], axis=-1)
        return X, v

    def residuo(self, modo):
        """Resíduo de um preditor fixo (modos 0 a 8) na grelha comum. Matriz 2D."""
        X, v = self.vizinhos()
        A, B, C = v[..., 0], v[..., 1], v[..., 2]
        pred = {
            0: lambda: 0 * A,
            1: lambda: A,
            2: lambda: B,
            3: lambda: C,
            4: lambda: A + B - C,
            5: lambda: A + ((B - C) >> 1),
            6: lambda: B + ((A - C) >> 1),
            7: lambda: (A + B) >> 1,
            8: lambda: med(A, B, C),
        }[modo]()
        return X - pred

    def residuo_ls(self):
        """Preditor linear por mínimos quadrados sobre a própria página."""
        X, v = self.vizinhos()
        Z = np.column_stack([np.ones(X.size), v.reshape(-1, 6)]).astype(np.float64)
        y = X.ravel().astype(np.float64)
        beta, *_ = np.linalg.lstsq(Z, y, rcond=None)
        pred = Z @ beta
        r2 = 1 - np.sum((y - pred) ** 2) / np.sum((y - y.mean()) ** 2)
        e = (y - np.round(pred)).astype(np.int64).reshape(X.shape)
        return e, beta, r2

    def contexto(self, K=None):
        """Classe de atividade local, em K quantis, na grelha comum."""
        K = K_CTX if K is None else K
        _, v = self.vizinhos()
        W, N, NW, NE = v[..., 0], v[..., 1], v[..., 2], v[..., 3]
        atividade = np.abs(W - NW) + np.abs(N - NW) + np.abs(N - NE)
        bordas = np.quantile(atividade, np.linspace(0, 1, K + 1)[1:-1])
        return np.searchsorted(bordas, atividade, side="right")

    def __len__(self):
        return int(np.asarray(self).size)

    def __array__(self, dtype=None):
        a = np.asarray(self.data)        # troca pelo nome do teu campo
        return a.astype(dtype) if dtype is not None else a
    