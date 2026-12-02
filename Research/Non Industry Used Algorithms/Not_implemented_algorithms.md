# Novos Algoritmos Matemáticos para Compressão *Lossless* de Imagem

Muitos compressores sem perdas (*lossless*) funcionam de forma parecida: percorrem a imagem linha a linha, tentam adivinhar o próximo píxel olhando para os vizinhos já conhecidos (acima e à esquerda) e guardam o erro dessa previsão. É o caso do PNG e do JPEG-LS. Formatos mais recentes (como o JPEG XL ou o WebP) são mais elaborados, mas também se apoiam em previsão e modelação do erro.

Abaixo estão **seis ideias matemáticas** que **não são usadas nos formatos comerciais correntes**. São ideias exploratórias: não temos conhecimento de uma implementação *lossless* madura de nenhuma delas.

> **Nossa fonte (`dev.tiff`):** 32 páginas em tons de cinzento, 8 bits, 1 canal. 22 páginas de $512\times512$ (*strips* de 16 linhas) e 10 de $1024\times1024$ (*strips* de 8 linhas). A entropia de 1.ª ordem vai de ≈ 5,1 a ≈ 7,8 bits/píxel (média 6,87).

---

## 1. Interpolação por EDPs elípticas (efeito "lona esticada")

* **O problema atual:** os compressores tradicionais só olham para trás (cima e esquerda) para adivinhar um píxel. Nunca sabem o que vem à frente.
* **Como funcionaria:** guarda-se só um conjunto de píxeis "âncora" espalhados pela imagem. Equações da física (como o calor a espalhar-se numa chapa) preenchem suavemente o espaço entre as âncoras, em todas as direções. Por fim, guardam-se as pequenas diferenças entre essa estimativa e a imagem real.
* **Pode ser bom para:** sombras, céus e curvas suaves.
* **O desafio:** resolver as equações para reconstruir a imagem é pesado, o que torna a abertura do ficheiro lenta.

---

## 2. Transporte ótimo (mover a "tinta" em vez de subtrair)

* **O problema atual:** com uma linha diagonal, comparar uma linha de píxeis com a de baixo dá erros grandes, porque a linha "andou para o lado".
* **Como funcionaria:** os valores de cinzento são tratados como montes de areia. Calcula-se o caminho mais curto para empurrar a areia de uma linha até formar a seguinte (a *distância de Wasserstein*) e guarda-se esse movimento em vez dos píxeis.
* **Pode ser bom para:** linhas inclinadas e curvas.
* **O desafio:** calcular o movimento ideal é muito lento.

---

## 3. Topologia e *Tree of Shapes* (mapa de curvas de nível)

* **O problema atual:** guardar a imagem grelha a grelha ignora que os objetos têm formas fechadas (como um círculo dentro de um quadrado).
* **Como funcionaria:** a imagem é vista como um mapa topográfico. Desenham-se as "curvas de nível" e organizam-se numa árvore (a forma A está dentro da B, que está dentro da C). Depois guarda-se o contorno e a cor de cada nível.
* **Pode ser bom para:** imagens com regiões grandes e uniformes (mapas, gráficos, desenhos).
* **O desafio:** descrever contornos muito irregulares pode gastar mais espaço do que o poupado nas cores.

---

## 4. *Lifting* sobre álgebra tropical (matemática sem ondulações)

* **O problema atual:** muitos compressores usam *wavelets* para separar detalhes finos de formas grandes. Em transições bruscas (texto preto em fundo branco), podem aparecer "ecos" à volta das letras, que custam bits extra.
* **Como funcionaria:** troca somas e multiplicações por **máximo** e **mínimo** entre vizinhos (álgebra tropical). Isto permite decompor a imagem em várias escalas com filtros morfológicos (erosão e dilatação), de forma reversível.
* **Pode ser bom para:** texto, capturas de ecrã e bordas nítidas.
* **O desafio:** sem matemática linear, é difícil criar fórmulas automáticas que se adaptem a qualquer imagem.

---

## 5. Autómatos celulares inversos (descobrir a "regra do jogo")

* **O problema atual:** os compressores estatísticos tratam padrões repetitivos (parede de tijolos, tecido) como coincidências e só os comprimem até certo ponto.
* **Como funcionaria:** procura-se uma regra local simples que, aplicada várias vezes a partir de uma semente, desenha a textura (como no *Jogo da Vida*). Guarda-se a regra e os poucos píxeis onde falha.
* **Pode ser bom para:** texturas geométricas, padrões repetitivos e fractais. Em padrões gerados exatamente por uma regra, o ganho pode ser enorme.
* **O desafio:** descobrir a regra a partir da imagem é um problema muito difícil, sem algoritmo eficiente geral. Em imagens reais, quase nenhuma textura obedece exatamente a uma regra simples.

---

## 6. Percursos adaptativos via árvores geradoras mínimas (o caminho mais suave)

* **O problema atual:** os formatos leem os píxeis numa ordem fixa (esquerda para a direita, cima para baixo), atravessando fronteiras bruscas entre objetos claros e escuros.
* **Como funcionaria:** a imagem vira um labirinto em que cada píxel está ligado aos vizinhos. Procura-se o percurso (uma árvore) que visita todos os píxeis passando pelas transições de cor mais suaves.
* **Pode ser bom para:** imagens com formas irregulares e alto contraste.
* **O desafio:** o ficheiro tem de guardar também o "mapa do labirinto". Esse mapa pode anular o espaço ganho.

---

## Resumo rápido

| Algoritmo | Ideia central | Melhor para... | Principal obstáculo |
| :--- | :--- | :--- | :--- |
| **EDPs elípticas** | Esticar uma superfície suave entre pontos fixos | Gradientes e sombras suaves | Muito pesado para descodificar |
| **Transporte ótimo** | Empurrar "tinta" de uma linha para a outra | Linhas diagonais e curvas | Cálculos lentos |
| **Topologia / *Tree of Shapes*** | Organizar a imagem como curvas de nível | Regiões grandes e uniformes | Contornos caros de descrever |
| ***Lifting* tropical** | Máximos e mínimos em vez de ondas lineares | Texto e bordas nítidas | Difícil de adaptar automaticamente |
| **Autómatos celulares** | Encontrar a regra que gera o padrão | Padrões sintéticos e repetitivos | Descobrir a regra é muito difícil |
| **Árvores geradoras (MST)** | Caminhar seguindo tons parecidos | Formas irregulares, alto contraste | O mapa do caminho ocupa espaço |

---

## Conclusões para a nossa fonte (`dev.tiff`)

**O que já sabemos**

* **Entropia alta em todas as páginas:** nenhuma página tem entropia de 1.ª ordem abaixo de ≈ 5,1 bits/píxel, e mesmo conhecendo o píxel da esquerda a entropia fica entre ≈ 4,8 e ≈ 6,8 bits/píxel (lida do gráfico). Imagens com grandes zonas planas ou sintéticas teriam valores bem mais baixos. Por isso, as ideias 3, 4 e 5 (zonas uniformes, texto, padrões exatos) parecem pouco adequadas a estes dados.
* ***Strips* de 8 ou 16 linhas:** as ideias 1, 2, 3 e 6 precisam de ver a imagem toda, ou pelo menos uma região grande. Se cada *strip* for tratada à parte, a "imagem" de cada uma tem só 8 ou 16 linhas de altura, e a geometria que estes métodos exploram quase desaparece.
* **Custo contra benefício:** quase todas têm um custo de cálculo ou de informação extra (âncoras, contornos, regra, mapa do caminho) que só compensa se o ganho nos resíduos for grande. Numa fonte com entropia alta, o ganho esperado nos resíduos é pequeno.

**O que falta medir** (ainda são hipóteses)

* O conteúdo real das páginas (suave, texturado, ruidoso). A medição simples seria a entropia dos resíduos do MED e do GAP: se ficar alta, o ruído domina e nenhuma destas ideias ajuda.

**Conclusão:** nenhuma das seis é candidata para o codec atual. Ficam como referência para o relatório. Os algoritmos a implementar são o LOCO-I e, depois, o CALIC.
