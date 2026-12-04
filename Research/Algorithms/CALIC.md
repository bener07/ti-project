# Algoritmo CALIC

O **CALIC** (*Context-based, Adaptive, Lossless Image Coding*, Wu e Memon, 1997) é uma referência de compressão **sem perdas** para imagens de tom contínuo em tons de cinzento, como os dados de 8 bits da `dev.tiff`. Usa uma vizinhança maior que o LOCO-I e codificação aritmética. Prevê cada píxel, corrige a previsão com o que aprendeu em contextos semelhantes e codifica o erro.

> **Nossa fonte (`dev.tiff`):** 32 páginas em tons de cinzento, 8 bits, 1 canal. 22 páginas de $ 512 \times 512 $ (*strips* de 16 linhas) e 10 de $1024\times1024$ (*strips* de 8 linhas).

> **Não confundir** com o **CALLIC** (2025), um método com redes neuronais descrito no ficheiro das redes neuronais. São algoritmos diferentes.

---

### 1. A Vizinhança (até 7 vizinhos)

Ao percorrer cada *strip* linha a linha, o CALIC olha para píxeis já conhecidos em **2 linhas** anteriores:

```
 coluna:     -2    -1     0    +1
 2 acima:                 nn   nne
 1 acima:          nw     n    ne
 atual:      ww    w      x
```

*(Vizinhança causal: Oeste $w$, Oeste-Oeste $ww$, Noroeste $nw$, Norte $n$, Nordeste $ne$, Norte-Norte $nn$ e Norte-Nordeste $nne$. Fora da imagem, os vizinhos são assumidos como zero. Se a* strip *for codificada de forma independente, o mesmo acontece nas duas primeiras linhas de cada* strip.*)*

---

### 2. Dois modos de operação

Antes de prever, o CALIC conta quantos valores distintos existem nos **6 vizinhos** $w, n, nw, ne, ww, nn$:

* **Modo binário (2 ou menos valores distintos):** codifica o píxel com um codificador aritmético adaptativo de 3 símbolos: primeiro valor, segundo valor, ou "nenhum dos dois" (escape, que volta ao modo contínuo). Não precisa de calcular gradientes.
* **Modo contínuo (mais de 2 valores distintos):** segue para a predição por gradientes e codificação do erro (Passos 3 e 4).

---

### 3. Predição: GAP (*Gradient-Adjusted Predictor*)

O **GAP** mede quanto a imagem varia na horizontal ($d_h$) e na vertical ($d_v$) à volta do píxel:

$$
d_h = \vert w - ww \vert + \vert n - nw \vert + \vert n - ne \vert
$$

$$
d_v = \vert w - nw \vert + \vert n - nn \vert + \vert ne - nne \vert
$$

Depois decide com base em $d_v - d_h$ e nos limiares $8$, $32$ e $80$:

* $d_v - d_h > 80$: aresta horizontal forte, prevê $w$.
* $d_v - d_h < -80$: aresta vertical forte, prevê $n$.
* Nos outros casos parte de $\hat{x}' = \frac{w+n}{2} + \frac{ne - nw}{4}$ e aproxima essa previsão de $w$ (se $d_v - d_h$ for positivo) ou de $n$ (se for negativo): aresta **moderada** ($>32$): média de $\hat{x}'$ com o vizinho; **fraca** ($>8$): $\frac{3\hat{x}' + \text{vizinho}}{4}$; **zona lisa** ($\le 8$): fica $\hat{x}'$.

---

### 4. Modelação de contexto e codificação

1. **Energia do erro:** estima a atividade local $\Delta$ combinando os gradientes ($d_h$ e $d_v$) com o erro do píxel anterior. Quantiza $\Delta$ em **8 níveis**, de zonas calmas a texturas muito rugosas.
2. **Padrão de textura:** compara os vizinhos com a previsão e guarda 8 bits ("maior ou menor que a previsão"). Junto com a energia, forma cerca de **576 contextos compostos** para corrigir a previsão.
3. **Cancelamento de viés (*bias*):** em cada contexto guarda só a **média** dos erros passados e soma-a à previsão do GAP. Como não aprende uma distribuição completa por contexto, o CALIC aguenta muitos contextos sem ficar com dados a menos em cada um.
4. **Codificação aritmética:** o erro final é enviado a um codificador aritmético adaptativo, com contexto nos 8 níveis de energia. Cada píxel gasta frações de bit, em vez de um número inteiro de bits como no Golomb-Rice.

---

## Conclusões para a nossa fonte (`dev.tiff`)

**O que já sabemos**

* **Caso adequado:** 8 bits e 1 canal em tons de cinzento, que é o que o CALIC espera.
* **Prever compensa:** a entropia de 1.ª ordem média é ≈ 6,87 bits/píxel e a informação mútua entre vizinhos é ≈ 0,35 a 1,95 bits (média ≈ 1 bit, lida do gráfico), só com o vizinho da esquerda. Há dependência para aproveitar, tal como no LOCO-I.
* **Mais exigente com as strips:** precisa de **2 linhas** anteriores (o LOCO-I só precisa de 1). Se cada *strip* for codificada de forma independente, as 2 primeiras linhas ficam com vizinhança incompleta: **12,5 %** dos píxeis nas páginas de 512 e **25 %** nas de 1024 (*strips* de 8 linhas). As páginas de 1024 são as mais afetadas.
* **Poucos píxeis por strip:** todas as *strips* têm **8192 píxeis**. Com as estatísticas a reiniciar a cada *strip*, há ≈ 14 píxeis por contexto de correção de viés (576 contextos) e ≈ 1000 por contexto do codificador aritmético (8 níveis).
* **Custo:** mais lento e com mais memória do que o LOCO-I.

**O que falta medir** (ainda são hipóteses)

* **Ganho face ao LOCO-I.** Na literatura, em imagens de teste típicas, o CALIC comprime alguns por cento mais do que o LOCO-I. Não sabemos se isso se mantém na `dev.tiff`. Em páginas ruidosas, o melhor preditor ganha pouco, porque o ruído domina o erro.
* **Quem aprende mais depressa numa *strip* de 8192 píxeis.** O LOCO-I tem mais contextos (365) mas guarda poucos números em cada um. O CALIC tem menos contextos de codificação (8), mas o codificador aritmético aprende uma distribuição inteira em cada um. Sem medir, não dá para dizer qual arranca melhor.
* **Modo binário:** só ajuda se houver zonas com 2 valores ou menos na vizinhança. Em dados com entropia alta deve ser raro. Falta contar.
* **Manter as estatísticas entre strips** (descodificação sequencial) ou reiniciar em cada uma (acesso independente a cada *strip*). A segunda opção penaliza mais o CALIC do que o LOCO-I.

**Conclusão:** só vale a pena depois de o LOCO-I estar feito. A decisão deve ser tomada comparando os **tamanhos reais** nas 32 páginas, página a página. O CALIC fica mais favorável se as estatísticas e as 2 linhas de contexto puderem continuar de uma *strip* para a seguinte.
