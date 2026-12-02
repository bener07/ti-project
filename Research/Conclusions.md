# Investigação
Começar investigação pela família de algoritmos preditivos no domínio espacial combinados com modelação de contexto e codificação entrópica

- Estudar domínio espacial (coordenadas (x;y))
- Modelar o contexto (analisar os pixeis vizinhos)
- Codificar de forma entrópica (implementação de técnicas como Golomb-Rice, Huffman, Codificação Aritmética ou rANS)

## Abordagens descartadas (com base nos metadados):

- Símbolo ao nível do byte (8 bits, 1 canal): Como as imagens são em escala de cinzentos (SamplesPerPixel = 1, BitsPerSample = 8, MINISBLACK) e os bits de um mesmo píxel não são independentes, não há correlação entre canais de cor para explorar nem vantagem em decompor a imagem em planos de bits isolados. O algoritmo deve operar diretamente sobre valores inteiros de $0$ a $255$.

- Vizinhança imediata ($n \le 3$): A elevada correlação espacial entre píxeis vizinhos reduz fortemente a entropia, mas contextos grandes sofrem de diluição estatística. Isto favorece preditores 2D que utilizam apenas os 3 vizinhos causais imediatos (esquerda, cima e diagonal superior esquerda).

- ~~Segmentação em strips (RowsPerStrip de 8 ou 16): Como a leitura e escrita ocorrem strip a strip (blocos de $8 \times 512$ ou $16 \times 1024$ píxeis), algoritmos que exigem grandes janelas de adaptação convergem mal antes de atingirem a fronteira da strip seguinte.~~ Basta ler a imagem completa (todas as strips) para memória antes de iniciar a compressão.

## Pontos de partida:

- JPEG-LS (Norma ISO/IEC 14495-1 / Algoritmo LOCO-I) Desenhado especificamente para imagens contínuas em escala de cinzentos com baixa complexidade. Utiliza exatamente os 3 píxeis vizinhos já processados ($A$ à esquerda, $B$ acima e $C$ na diagonal superior esquerda) através do preditor não-linear MED (Median Edge Detector), que deteta arestas horizontais e verticais, seguido de modelação de contexto por gradientes e codificação de Golomb-Rice adaptativa.

- CALIC (Context-Based, Adaptive, Lossless Image Coding): O seu objetivo é maximizar a taxa de compressão sem perdas em escala de cinzentos. Introduz o preditor GAP (Gradient-Adjusted Predictor) e uma técnica de quantização de contextos que resolve precisamente o problema de explosão combinatória (diluição de contexto) mencionado na análise de entropia.

- Filtros Preditivos do PNG (RFC 2083) + Codificação Entrópica Pura: Como baseline rápido de implementar, analisa os quatro preditores espaciais do PNG (Sub, Up, Average e Paeth — este último também baseado nos vizinhos $A$, $B$ e $C$). Em vez de usares o algoritmo DEFLATE (LZ77) do PNG, substitui a etapa final por Huffman adaptativo ou rANS (Asymmetric Numeral Systems), que lidam muito melhor com a distribuição centrada no zero dos resíduos de predição.

- JPEG XL (Modo Lossless / Modular): Representa o estado da arte atual em compressão sem perdas. Vale a pena consultar a arquitetura do seu modo Modular, que combina preditores locais ponderados, árvores de decisão para seleção de contexto e codificação ANS.

- JPEG 2000 Lossless (Transformada Wavelet 5/3 reversível) e LZW: Úteis apenas como termos de comparação (benchmarks). Algoritmos puramente baseados em dicionários 1D (como o LZW ou DEFLATE aplicados diretamente aos píxeis) têm mau desempenho em imagens naturais de 8 bits porque não exploram a continuidade tonal bidimensional.

## Algoritmos

- ### [[LOCO-I]] (JPEG-LS): 
  Resolve a Diluição Estatística ($n \le 3$): Aumentar o tamanho do contexto reduz a entropia condicional, mas aumenta o número $K$ de parâmetros do modelo, introduzindo um custo assintótico de $(K \log n)/(2n)$ por amostra. Quando $K$ é grande face ao número $n$ de píxeis, ocorre a **diluição de contexto** degradando as estimativas de probabilidade.

- ### [[CALIC]]
  O seu objetivo é maximizar a taxa de compressão sem perdas em escala de cinzentos. Introduz o preditor GAP (Gradient-Adjusted Predictor) e uma técnica de quantização de contextos que resolve precisamente o problema de explosão combinatória (diluição de contexto) mencionado na análise de entropia.

- ### [[Filtros Preditivos PNG]]
  Antes de comprimir os dados com o algoritmo **Deflate** (LZ77 + Huffman), o **PNG** aplica um passo de **filtragem linha a linha (**_**scanlines**_**)** sem perdas (_lossless_). No contexto da imagem de satélite `dev.tiff` (8 bits, 1 canal de intensidade), este passo transforma os valores absolutos dos píxeis em pequenas diferenças locais, facilitando a descoberta de padrões repetitivos pelo Deflate.
  

## Roteiro de Investigação:

- Testar preditores espaciais sobre o dev.tiff: Implementa preditores simples que estimem o píxel atual $\hat{X}$ a partir de $A$, $B$ e $C$ (por exemplo: $\hat{X} = A$, $\hat{X} = \lfloor(A+B)/2\rfloor$, filtro de Paeth e o preditor MED do JPEG-LS) e calcula a entropia de ordem 0 dos resíduos ($e = X - \hat{X}$). Vais observar que o histograma deixa de ser disperso e concentra-se fortemente em torno de $0$ (distribuição Laplaciana).

- Quantizar os gradientes de contexto: Para evitar que o número de contextos cresça demasiado face ao número de píxeis disponíveis (sobretudo em imagens $512 \times 512$ ou dentro de uma strip de 8 linhas), agrupa as diferenças locais ($B - C$ e $C - A$) em poucos intervalos (bins quantizados) antes de condicionar as probabilidades.

- Adequar o codificador entrópico à distribuição dos resíduos: Como os erros de predição seguem uma distribuição geométrica bilateral centrada em zero, investiga a codificação de Golomb-Rice (que mapeia inteiros com sinal para naturais através do mapping de Rice e evita o custo de armazenar grandes tabelas de frequências por strip) ou a Codificação Aritmética / rANS.

- Tratar as fronteiras de strip: Verifica se o codec deverá comprimir cada strip de forma independente. Caso seja obrigatório, garante que o preditor na primeira linha de cada strip (onde não existe vizinho superior $B$) reverte para predição 1D horizontal ($\hat{X} = A$), evitando dependências entre strips.
