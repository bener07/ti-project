# Filtros Preditivos do PNG

Antes de comprimir os dados com o **Deflate** (LZ77 + Huffman), o **PNG** aplica uma **filtragem linha a linha** (*scanlines*) sem perdas. Cada valor é substituído pela diferença para uma previsão feita com píxeis vizinhos. As diferenças ficam concentradas perto de $0$, o que facilita a compressão (sobretudo a parte Huffman do Deflate).

> **Nossa fonte (`dev.tiff`):** 32 páginas em tons de cinzento, 8 bits, 1 canal. 22 páginas de $512\times512$ (*strips* de 16 linhas) e 10 de $1024\times1024$ (*strips* de 8 linhas).

---

## 1. Como funciona a filtragem

* **Operação por byte:** na `dev.tiff` cada píxel é **1 byte**, por isso os filtros atuam diretamente nos valores de intensidade, com aritmética módulo 256 ($\bmod 256$). *(Numa imagem RGB de 24 bits, cada byte seria comparado com o byte do mesmo canal no píxel anterior.)*
* **Byte de identificação:** cada linha filtrada começa com **1 byte extra** (`0` a `4`) que indica o filtro usado nessa linha.
* **Vizinhança (3 vizinhos já conhecidos):**

```
+---+---+
| c | b |  <-- Linha anterior
+---+---+
| a | x |  <-- Linha atual
+---+---+
```

* `a`: píxel à **esquerda**.
* `b`: píxel **acima**.
* `c`: píxel na **diagonal superior esquerda**.

*Fora da imagem, os vizinhos valem `0`: na 1.ª linha valem `0` os vizinhos `b` e `c`; na 1.ª coluna valem `0` os vizinhos `a` e `c`. Se cada* strip *for codificada de forma independente, a 1.ª linha de cada* strip *fica na situação da 1.ª linha da imagem.*

---

## 2. Os 5 tipos de filtro

O codificador escolhe um filtro para cada linha:

| Código | Nome | O que faz | Filtragem $\text{Filt}(x)$ |
| :--- | :--- | :--- | :--- |
| **`0`** | **None** | Envia o píxel original. | $x$ |
| **`1`** | **Sub** | Subtrai o vizinho da **esquerda**. | $x - a$ |
| **`2`** | **Up** | Subtrai o vizinho de **cima**. | $x - b$ |
| **`3`** | **Average** | Subtrai a **média inteira** de esquerda e cima. | $x - \lfloor (a + b) / 2 \rfloor$ |
| **`4`** | **Paeth** | Subtrai o vizinho (`a`, `b` ou `c`) mais próximo de $p = a + b - c$. | $x - \text{PaethPredictor}(a, b, c)$ |

*(Na descodificação soma-se a previsão de volta ao byte filtrado, também com $\bmod 256$.)*

---

## 3. O preditor Paeth (filtro 4)

1. Calcula a previsão base: $p = a + b - c$
2. Calcula a distância de $p$ a cada vizinho:
   * $p_a = \vert p - a \vert$, $p_b = \vert p - b \vert$, $p_c = \vert p - c \vert$
3. Escolhe o vizinho com a **menor distância**. Em caso de empate, a prioridade é `a`, depois `b`, depois `c`.

Em zonas suaves a previsão aproxima-se de um plano. Perto de arestas, o filtro tende a copiar o vizinho mais parecido em vez de misturar valores de lados diferentes.

---

## 4. Como se escolhe o filtro

* **Seleção adaptativa por linha:** o codificador testa os 5 filtros em cada linha, lê os bytes resultantes como diferenças com sinal ($-128$ a $+127$) e escolhe o filtro com a **menor soma de valores absolutos**. É a heurística recomendada pela especificação do PNG.
* **Filtro fixo:** para ser mais rápido, pode usar-se sempre o `4` (Paeth), que costuma dar bons resultados em imagens de tons contínuos. Não é garantido que seja o melhor numa dada imagem.

---

## 5. Conclusões para a nossa fonte (`dev.tiff`)

**O que já sabemos**

* **Caso simples:** 1 byte por píxel e 1 canal. Os filtros aplicam-se diretamente, sem tratar canais de cor.
* **Há redundância para remover:** a informação mútua entre píxeis vizinhos é maior que zero em todas as páginas (entre ≈ 0,35 e ≈ 1,95 bits, média ≈ 1 bit, valores lidos do gráfico). Os filtros que subtraem um vizinho têm, por isso, algo a aproveitar. *Atenção:* esse estudo só mediu o vizinho da esquerda. Os filtros `Up`, `Average` e `Paeth` usam também a linha de cima.
* **As páginas são muito diferentes:** a entropia de 1.ª ordem vai de ≈ 5,1 a ≈ 7,8 bits/píxel (média 6,87). Um filtro fixo não será o melhor em todas as páginas, e escolher por linha é barato e adapta-se.
* **Strips pequenas:** nos dois tamanhos cada *strip* tem **8192 píxeis** ($512\times16$ e $1024\times8$). Com o byte de filtro ficam com 8208 ou 8200 bytes, menos do que a janela de 32 KB do Deflate, por isso a janela não limita nada. O custo de comprimir cada *strip* à parte está noutros pontos:
  * o Deflate arranca com o dicionário vazio e com tabelas de Huffman novas;
  * a 1.ª linha da *strip* não tem linha acima (6,25 % dos píxeis nas páginas de 512 e 12,5 % nas de 1024).
* **Limite do método:** o PNG só usa 3 vizinhos, não modela o erro por contexto e o Deflate é um compressor genérico. Serve como **referência para comparar**, não como objetivo do codec.

**O que falta medir** (ainda são hipóteses)

* A entropia dos resíduos de cada filtro, por página, e a do filtro escolhido linha a linha. Comparar com $H(X) \approx 6{,}87$ mostra quanto cada preditor poupa antes de qualquer codificador.
* Se o LZ77 acrescenta algo além do Huffman. Com entropia alta há poucas sequências repetidas exatas, por isso é *provável* que ajude pouco.
* A perda de comprimir *strip a strip* em vez da imagem inteira.
