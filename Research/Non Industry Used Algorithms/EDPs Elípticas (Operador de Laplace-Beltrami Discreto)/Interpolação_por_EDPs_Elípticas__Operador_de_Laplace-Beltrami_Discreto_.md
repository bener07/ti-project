# Interpolação por EDPs Elípticas (e o Operador de Laplace-Beltrami Discreto)

A **interpolação por Equações Diferenciais Parciais (EDPs) elípticas** reconstrói uma imagem completa a partir de uma pequena fração dos seus píxeis (dados esparsos). É a base do preenchimento de falhas (*inpainting*) e de codecs de imagem **com perdas** baseados em EDPs.

> **Nossa fonte (`dev.tiff`):** 32 páginas em tons de cinzento, 8 bits, 1 canal. 22 páginas de $512\times512$ (*strips* de 16 linhas) e 10 de $1024\times1024$ (*strips* de 8 linhas).

---

## 1. A ideia principal (analogia da temperatura)

Imagine que uma imagem em tons de cinzento é uma chapa metálica plana:

* **Píxeis conhecidos ($K$):** pontos onde fixamos uma temperatura exata (por exemplo, $0$ para preto e $255$ para branco). Em matemática, é uma **condição de fronteira de Dirichlet**.
* **Píxeis desconhecidos ($\Omega \setminus K$):** o resto da chapa.
* **Difusão:** deixamos o calor espalhar-se a partir dos pontos conhecidos até atingir o **equilíbrio** (estado estacionário). A distribuição de temperaturas final dá os valores que faltavam.

---

## 2. O modelo matemático

Deixa-se evoluir a imagem $u$ num "tempo" artificial $t$ até nada mudar ($\partial_t u = 0$):

$$\partial_t u = L u \quad \text{nos píxeis desconhecidos, com } u = f \text{ nos píxeis conhecidos}$$

O operador **$L$** é um **operador diferencial elíptico** que dita *como* a informação se espalha. No equilíbrio ($t \to \infty$) fica a **EDP elíptica**:

$$L u = 0$$

### Os operadores mais comuns (do mais simples ao mais avançado)

1. **Difusão homogénea (Laplaciano: $L u = \Delta u$):**
   * Espalha a informação por igual em todas as direções.
   * *Vantagem:* rápida, sem parâmetros e respeita o princípio do máximo-mínimo (nunca cria valores fora do intervalo dos píxeis conhecidos).
   * *Desvantagem:* cria "picos" à volta dos píxeis isolados e esbate contornos.

2. **Difusão bi-harmónica ($L u = -\Delta^2 u$):**
   * Aplica o Laplaciano duas vezes. Dá transições mais suaves (como as *splines* de placa fina) e evita os picos. Pode criar pequenas oscilações junto a bordas muito contrastadas.

3. **Difusão anisotrópica realçadora de bordas — EED ($L u = \text{div}\big(g(\nabla u_\sigma \nabla u_\sigma^\top)\,\nabla u\big)$):**
   * Usa um tensor de difusão que **bloqueia** a passagem de cor através das bordas e **permite** que flua ao longo delas. É a que dá melhor qualidade visual nos codecs de EDPs. É **não linear**, por isso a solução tem de ser calculada por iterações.

---

## 3. Onde entra o Operador de Laplace-Beltrami discreto?

O **operador de Laplace-Beltrami ($\Delta_g$)** generaliza o Laplaciano a superfícies curvas ou malhas arbitrárias. Numa grelha plana de píxeis reduz-se ao Laplaciano comum, e interessa quando passamos ao computador (mundo discreto):

* **Na grelha regular (diferenças finitas):** $\Delta u = 0$ resume-se a uma regra simples: **cada píxel desconhecido é a média dos seus 4 vizinhos** (cima, baixo, esquerda, direita):
  $$u_{i,j} = \frac{u_{i+1,j} + u_{i-1,j} + u_{i,j+1} + u_{i,j-1}}{4}$$
  Resolver todos os píxeis ao mesmo tempo dá um sistema linear grande, que se resolve por métodos iterativos.
* **Em malhas adaptativas (triangulações, árvores binárias):** a imagem é dividida em triângulos (por exemplo, *B-tree Triangular Coding*) e só se guardam os vértices essenciais. Os valores do interior obtêm-se por interpolação (linear em cada triângulo, ou por um operador discreto sobre a malha).
* **Com campos vetoriais esparsos ($\Delta u = \nabla \cdot v$):** guarda-se só o gradiente nas bordas, num campo esparso $v$, e resolve-se a equação de Poisson para reconstruir a imagem.

---

## 4. Como isto é usado na compressão de imagem (com perdas)

Ao contrário do JPEG (blocos de $8\times8$ e frequências), os codecs de EDPs funcionam assim:

1. **Seleção esparsa (codificação):** escolhe-se um pequeno conjunto de píxeis importantes (por exemplo, junto às bordas) e descarta-se a grande maioria (tipicamente 95 % a 98 %). **Guardar as posições** desses píxeis (a "máscara") também custa bits, e costuma ser uma parte grande do ficheiro.
2. **Otimização tonal:** ajustam-se ligeiramente os cinzentos guardados para que a difusão dê o resultado mais próximo possível do original.
3. **Reconstrução (descodificação):** coloca-se os poucos píxeis numa tela vazia e resolve-se $Lu = 0$. Não há artefactos de bloco como no JPEG.

**O resultado é uma aproximação**, não a imagem exata. Para fazer **compressão sem perdas** teria de se guardar também o resíduo $r = f - \text{round}(u)$ de **todos** os píxeis e codificá-lo sem perdas:

$$\text{tamanho} = \text{máscara} + \text{tons guardados} + \text{resíduo}$$

---

## 5. Conclusões para a nossa fonte (`dev.tiff`)

**O que já sabemos**

* **O resíduo tem de ser pequeno para compensar:** uma reconstrução suave só explica a parte suave da imagem. Os detalhes e o ruído ficam todos no resíduo. A entropia é alta em todas as páginas (1.ª ordem entre ≈ 5,1 e ≈ 7,8 bits/píxel; mesmo conhecendo o píxel da esquerda, entre ≈ 4,8 e ≈ 6,8), por isso é *provável* que o resíduo continue grande.
* **Custo extra:** a máscara e os tons guardados somam-se ao resíduo. Já o LOCO-I e o CALIC usam todos os vizinhos já descodificados, sem máscara.
* ***Strips* de 8 ou 16 linhas:** cada *strip* tem 8192 píxeis e seria uma "chapa" de 8 ou 16 linhas de altura, onde quase todos os píxeis estão perto da fronteira da *strip*. Isso estraga a ideia de espalhar a informação em todas as direções. Seria preciso guardar uma máscara por *strip*.
* **Descodificação pesada:** são 16 252 928 píxeis na `dev.tiff`, e cada página exigiria resolver um sistema grande (ou várias iterações no caso da EED).
* **Parente sem perdas que já conhecemos:** a ideia de prever píxeis a partir de vizinhos **de todos os lados** existe em versão sem perdas na compressão **do grosso para o fino** (como o FMT, no ficheiro das redes neuronais). Todos os píxeis são guardados e cada novo é previsto a partir de píxeis já descodificados à volta. Numa *strip* de 8 linhas só cabem 3 níveis.

**O que falta medir** (ainda são hipóteses)

* Uma experiência simples numa página: guardar 5 % a 10 % dos píxeis (grelha regular), reconstruir com a média dos 4 vizinhos, calcular a entropia do resíduo e somar o custo da máscara. Comparar com a entropia do resíduo do MED.

**Conclusão:** não é candidato para o codec atual. É útil para explicar a ideia de "interpolar a partir de poucos pontos" no relatório, mas é uma técnica sobretudo **com perdas**, e esta fonte tem pouca zona suave para a aproveitar.
