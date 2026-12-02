# Algoritmo LOCO-I (JPEG-LS)

O **LOCO-I** comprime imagens de 8 bits **sem perdas** (*lossless*): prevê o valor de cada píxel a partir dos seus vizinhos e codifica apenas o erro da previsão.

> **Nossa fonte (`dev.tiff`):** 32 páginas em tons de cinzento, 8 bits, 1 canal. 22 páginas de $512\times512$ (*strips* de 16 linhas) e 10 de $1024\times1024$ (*strips* de 8 linhas).

---

### 1. A Vizinhança (4 vizinhos)

Ao percorrer a imagem linha a linha, usa apenas os 4 vizinhos já conhecidos do píxel atual ($x$):

```text
+---+---+---+
| c | b | d |  <-- Linha anterior
+---+---+---+
| a | x |      <-- Linha atual
+---+---+
```

Calcula três diferenças entre os vizinhos:

$$D_1 = d - b, \qquad D_2 = b - c, \qquad D_3 = c - a$$

* **Se $D_1 = D_2 = D_3 = 0$ (zona totalmente lisa, com $a=b=c=d$):** ativa o **Modo *Run*** (Passo 4).
* **Caso contrário:** segue no **Modo Regular** (Passo 3).

---

### 2. Contextos: Limiares e Simetria

Para não criar milhares de combinações quase vazias, o algoritmo agrupa situações parecidas em **365 contextos**:

* **Limiares ($T_1 = 3$, $T_2 = 7$, $T_3 = 21$):** agrupam cada diferença $D_i$ (de $-255$ a $+255$) em apenas **9 categorias** (de $-4$ a $+4$):
  * `0`: diferença $0$ (liso)
  * `±1`: diferenças de $1$ a $2$ (variação leve)
  * `±2`: diferenças de $3$ a $6$ (transição suave)
  * `±3`: diferenças de $7$ a $20$ (aresta moderada)
  * `±4`: diferenças $\ge 21$ (aresta forte)
* **Fusão de contextos simétricos:** passar de escuro para claro (`+`) tem a mesma estatística que passar de claro para escuro (`-`). Se o primeiro número não nulo do trio de categorias $(Q_1, Q_2, Q_3)$ for negativo, o algoritmo inverte todos os sinais do trio (ex.: `(-3, +1, 0)` passa a `(+3, -1, 0)`) e inverte também o sinal do erro de predição. Isto reduz os contextos para metade ($9^3 = 729 \to 365$). *(O contexto $(0,0,0)$ corresponde ao Modo Run.)*

---

### 3. Modo Regular (zonas com variação ou bordas)

#### Predição (MED — *Median Edge Detector*)

Adivinha o valor de $x$ evitando misturar valores de lados diferentes de uma aresta:

$$\hat{x} = \begin{cases} \min(a, b) & \text{se } c \ge \max(a, b) \\ \max(a, b) & \text{se } c \le \min(a, b) \\ a + b - c & \text{caso contrário} \end{cases}$$

* **$c$ maior ou igual a $a$ e a $b$** (indício de aresta): prevê o **menor** de $a$ e $b$.
* **$c$ menor ou igual a $a$ e a $b$** (indício de aresta): prevê o **maior** de $a$ e $b$.
* **$c$ entre $a$ e $b$** (sem aresta): continua o plano com $a + b - c$.

*(Soma ainda uma pequena correção adaptativa $C[Q]$, própria de cada contexto, para eliminar desvios sistemáticos. O resultado é limitado a $[0, 255]$.)*

#### Codificação (Golomb-Rice)

Como o erro ($\text{Errval} = x - \hat{x}$) fica quase sempre perto de zero, gasta poucos bits:

* **Mapeamento (zig-zag):** converte erros com sinal em inteiros $\ge 0$ por ordem de frequência ($0 \to 0$, $-1 \to 1$, $+1 \to 2$, $-2 \to 3$, $+2 \to 4\dots$).
* **Divisão por $2^k$:** divide o número mapeado $M$ por $2^k$ (com $k$ adaptado a cada contexto), obtendo um quociente $q$ e um resto $r$.
* **Bits:** escreve $q$ em **unário** ($q$ zeros seguidos de `1`) e $r$ em **binário** com $k$ bits. *(Ex.: para $k=2$ e erro $+2 \to M=4$, tem-se $q=1$ e $r=0$, o que dá `0100`: 4 bits em vez de 8.)*

---

### 4. Modo *Run* (zonas planas)

Em vez de gastar no mínimo $1$ bit por píxel, conta quantos píxeis seguidos na linha são iguais a $a$ e guarda apenas o **comprimento da sequência**. Quando o valor muda, codifica esse píxel de interrupção e regressa ao Modo Regular.

---

### Vantagens principais

* **Baixa memória:** só precisa de **1 linha** anterior da imagem (mais as tabelas dos contextos).
* **Muito rápido:** usa somas, subtrações, comparações e *bit-shifts*, sem operações pesadas.
* **Aprende depressa:** guarda poucos números por contexto (basicamente o parâmetro $k$ do Golomb). O `RESET = 64` divide os contadores por $2$ de vez em quando, para que o modelo vá esquecendo o passado e acompanhe a imagem.

---

## Conclusões para a nossa fonte (`dev.tiff`)

**O que já sabemos**

* **Caso ideal:** 8 bits e 1 canal é exatamente o caso para que o LOCO-I foi desenhado.
* **Prever compensa:** a entropia de 1.ª ordem média é ≈ 6,87 bits/píxel (contra 8) e a informação mútua entre vizinhos é ≈ 0,35 a 1,95 bits (média ≈ 1 bit, lida do gráfico). Os vizinhos ajudam a adivinhar o píxel, por isso prever e codificar só o erro deve compensar. *Atenção:* a informação mútua medida é só com o vizinho da esquerda. O LOCO-I usa também a linha de cima.
* **Compatível com as strips:** precisa de **1 linha** anterior e as *strips* têm 16 ou 8 linhas. Se cada *strip* for codificada de forma independente, só a 1.ª linha fica sem vizinhos de cima (6,25 % dos píxeis nas páginas de 512 e 12,5 % nas de 1024).
* **Poucos píxeis por strip:** todas as *strips* têm **8192 píxeis** ($512\times16$ e $1024\times8$). Com 365 contextos, se as estatísticas reiniciarem a cada *strip*, dá em média ≈ 22 píxeis por contexto. É pouco, mas o LOCO-I aguenta-se porque aprende poucos números por contexto. Um contexto de 2 bytes (65 536 combinações) seria demasiado grande para 8192 píxeis.
* **Modo Run:** só dispara com $a=b=c=d$. Em dados com entropia tão alta (nenhuma página abaixo de ≈ 5,1 bits/píxel) isto deve ser raro.

**O que falta medir** (ainda são hipóteses)

* A fração de píxeis codificados em Modo Run. Se for muito pequena, o modo contribui pouco para o resultado.
* O ganho de **manter as estatísticas de uma *strip* para a seguinte** (descodificação sequencial) face a reiniciá-las em cada *strip* (acesso independente a cada *strip*).
* O tamanho real comprimido das 32 páginas. As entropias medidas são só uma indicação, e as de ordem $n=3$ estão enviesadas para baixo.

**Conclusão:** bom algoritmo base para o codec. É simples, rápido, de baixa memória e serve de referência aos outros. Com $H(X)\approx 6{,}9$ bits/píxel, é de esperar uma compressão moderada (a confirmar por medição).
