# Transporte Ótimo Discreto e Geodésicas de Wasserstein

O **Transporte Ótimo** é uma área da matemática que estuda a forma mais barata de mover "massa" (areia, probabilidades ou valores de píxeis) de uma configuração inicial para uma final. Desta ideia saem as **Geodésicas de Wasserstein**, que definem o "caminho mais curto" (ou a "média" natural) entre duas distribuições.

> **Nossa fonte (`dev.tiff`):** 32 páginas em tons de cinzento, 8 bits, 1 canal. 22 páginas de $512\times512$ (*strips* de 16 linhas) e 10 de $1024\times1024$ (*strips* de 8 linhas).

---

## 1. O problema do transporte ótimo discreto

Imagine vários montes de areia num local (distribuição $r$) e vários buracos noutro (distribuição $c$), com a mesma quantidade total de areia.

* **Distribuições discretas:** representam-se como histogramas (vetores $r$ e $c$) ou como nuvens de pontos $X = \{X_i\}$ e $Y = \{Y_j\}$.
* **Matriz de custo ($M$):** quanto custa mover uma unidade de massa da posição $i$ para a posição $j$ (por exemplo, a distância ao quadrado $\Vert X_i - Y_j \Vert^2$).
* **Plano de transporte ($P$):** matriz em que $p_{ij}$ diz *quanta* massa sai de $i$ e vai para $j$. A soma de cada linha tem de dar $r$ e a soma de cada coluna tem de dar $c$.

### A distância de Wasserstein (*Earth Mover's Distance*)

O objetivo é encontrar o plano $P^*$ que minimiza o custo total:

$$
W(X, Y)^2 = \min_{P} \sum_{i,j} P_{ij} \, \Vert X_i - Y_j \Vert^2
$$

* **Em 1D (uma dimensão):** é muito rápido. Para duas nuvens com o mesmo número de pontos e o mesmo peso, ordenam-se os pontos de $X$ e de $Y$ e liga-se o 1.º ao 1.º, o 2.º ao 2.º, etc. Para histogramas, o mesmo resultado obtém-se comparando as somas acumuladas. O plano resultante é "monótono" (nunca se cruzam caminhos).
* **Em dimensões superiores:** o cálculo exato por programação linear é muito lento. Duas técnicas para acelerar:
  1. ***Sliced Wasserstein* (Rabin et al.):** projeta-se a nuvem em várias retas 1D aleatórias, resolve-se o problema fácil em cada uma e faz-se a média. É uma distância parecida, não igual, à de Wasserstein.
  2. **Distâncias de Sinkhorn (Cuturi):** acrescenta-se um termo de **entropia** ao problema, de modo que a massa se espalha ligeiramente em vez de seguir um plano rígido. Assim, o problema resolve-se com multiplicações repetidas de matrizes por vetores (algoritmo de Sinkhorn), muito mais depressa. O preço é um plano ligeiramente "desfocado".

---

## 2. Geodésicas de Wasserstein (interpolação por deslocamento)

Para misturar duas imagens ou formas (por exemplo, um círculo $\rho_0$ e um quadrado $\rho_1$), há duas maneiras:

1. **Interpolação linear comum:** $(1-t)\rho_0 + t\rho_1$.
   * *O que acontece:* o círculo vai ficando transparente no mesmo sítio enquanto o quadrado aparece noutro. Não há movimento.
2. **Geodésica de Wasserstein (*displacement interpolation*, McCann):**
   * *O que acontece:* **desloca-se a massa** ao longo do caminho ótimo. O círculo deforma-se e viaja até se transformar no quadrado.

### A fórmula da geodésica

Pelo Teorema de Brenier, quando o custo é a distância ao quadrado (e $\rho_0$ não tem "pontos com massa concentrada"), o transporte ótimo é dado pelo gradiente de uma função convexa, $\nabla\psi$. É um mapa que diz para onde vai cada partícula $x$.

No instante $t \in [0, 1]$, cada partícula está a meio caminho entre a origem $x$ e o destino $\nabla\psi(x)$:

$$
x_t = (1-t)\,x + t\,\nabla\psi(x)
$$

A distribuição $\rho_t$ formada por todas as partículas nesse instante é a **geodésica de Wasserstein**.

*Em dados discretos (como píxeis), o mapa pode não existir, porque o ótimo pode ter de dividir a massa de um ponto por vários destinos. Nesse caso usa-se o plano $P$: cada pacote de massa $p_{ij}$ está, no instante $t$, na posição $(1-t)X_i + tY_j$.*

Robert McCann mostrou que muitas energias físicas (como a energia interna de um gás) são **convexas ao longo destas geodésicas** (*displacement convexity*). Isto ajuda a garantir que os estados de equilíbrio são únicos.

---

## 3. Baricentros de Wasserstein (médias de distribuições)

Para **várias** distribuições $\{Y^1, \dots, Y^J\}$ com pesos $\rho_j$, o **baricentro de Wasserstein** é

$$
\text{Bar}(\rho_j, Y^j) = \arg\min_X \sum_{j} \rho_j \, W(X, Y^j)^2
$$

É o "centro de gravidade" no espaço das distribuições. Na mistura de texturas (Rabin et al.), o baricentro entre uma textura de tijolos e uma de relva dá uma textura intermédia coerente, que funde formas e cores sem sobreposições artificiais.

---

## 4. Como se poderia usar na compressão sem perdas

A ideia (ver `Not_implemented_algorithms.md`, ponto 2) é tratar cada linha da imagem como uma distribuição 1D, em que a "massa" em cada coluna é o valor de cinzento. Em vez de subtrair a linha anterior, calculava-se o plano de transporte entre duas linhas seguidas e guardava-se esse plano. Uma aresta diagonal "andou para o lado" de uma linha para a seguinte, e o transporte seguiria esse deslocamento.

Entre duas linhas o problema é 1D, por isso o cálculo **não é lento**. Os obstáculos são outros:

* **Massas diferentes:** duas linhas raramente têm a mesma soma de valores de cinzento. É preciso normalizar (e guardar a soma) ou usar transporte "desequilibrado". Ao normalizar, as massas deixam de ser inteiras, e a reconstrução exata de valores de 8 bits fica mais difícil.
* **O plano custa quase tanto como a linha:** o plano monótono entre duas linhas de $n$ colunas tem até $2n-1$ entradas diferentes de zero (1023 para $n=512$, 2047 para $n=1024$). São números da mesma ordem de grandeza que a própria linha ($n$ valores), por isso, sem mais estrutura, não há poupança.
* **Só ajuda com deslocamentos:** só compensa se uma linha for sobretudo uma versão deslocada da anterior.
* **Não modela ruído:** mover massa não explica variações aleatórias de píxel para píxel.

---

## 5. Conclusões para a nossa fonte (`dev.tiff`)

**O que já sabemos**

* **Caber nas *strips* cabe:** só usa duas linhas, por isso funciona com *strips* de 8 ou 16 linhas.
* **Os dados parecem pouco favoráveis:** a entropia é alta em todas as páginas (1.ª ordem entre ≈ 5,1 e ≈ 7,8 bits/píxel; mesmo conhecendo o píxel da esquerda, entre ≈ 4,8 e ≈ 6,8). Isso aponta para variação de píxel para píxel que o transporte não explica.
* **Já existe alternativa sem custo extra:** o MED (LOCO-I) e o GAP (CALIC) usam `nw`, `n` e `ne` para acompanhar arestas inclinadas, e o descodificador repete o cálculo sozinho, sem receber plano nenhum.

**O que falta medir** (ainda são hipóteses)

* Para cada par de linhas consecutivas, qual o deslocamento horizontal $s$ (por exemplo, entre $-8$ e $+8$) que minimiza $\sum_j \vert x_{i,j} - x_{i-1,j+s} \vert$, e com que frequência. Se o melhor $s$ for quase sempre $0$, o transporte não tem nada a acrescentar.
* A entropia dos resíduos do MED e do GAP, como referência.

**Conclusão:** não é candidato para o codec. O transporte ótimo é uma boa ferramenta para **misturar ou deformar** imagens e texturas, mas não para reduzir a entropia nesta fonte.
