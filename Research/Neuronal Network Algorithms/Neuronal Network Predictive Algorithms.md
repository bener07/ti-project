# Guia Simples: Algoritmos de Compressão *Lossless* com Redes Neuronais (Imagens 2D *Greyscale*)

## Como funciona a ideia base?

Na compressão sem perdas (*lossless*) não se pode apagar nenhum detalhe. O truque das redes neuronais preditivas é **adivinhar cada píxel** antes de o guardar, olhando para píxeis já conhecidos:

1. **Adivinhar:** a rede calcula as probabilidades do próximo píxel (ou do erro da previsão).
2. **Comprimir:** quanto mais certeira for a previsão, menos bits o codificador aritmético precisa para guardar o valor real.

O codificador e o descodificador têm de calcular **exatamente as mesmas probabilidades**, senão a imagem não é recuperada. Com redes neuronais isto exige cuidado (por exemplo, cálculos com inteiros ou arredondamentos idênticos nas duas máquinas).

> **Nota:** a maioria destes métodos foi desenvolvida e avaliada em fotografias a cores. Só o LFC-UNet e o LC-TMNet foram feitos para imagens médicas. Não conhecemos resultados em dados como a `dev.tiff`.

---

## 1. Modelos píxel a píxel (autorregressivos)

Leem e preveem a imagem **um píxel de cada vez**, da esquerda para a direita e de cima para baixo.

* **PixelRNN, PixelCNN e PixelCNN++**
  * **O que fazem:** usam filtros "mascarados" que impedem a rede de espreitar píxeis ainda não lidos. O *PixelCNN++* usa uma mistura de curvas logísticas discretas em vez de uma tabela de 256 probabilidades, o que o torna mais leve.
  * **Vantagem:** compressões muito boas.
  * **Desvantagem:** muito lentos a descomprimir, porque calculam um píxel após o outro.

* **P²-LLM (*Next-Pixel Prediction LLM*, NeurIPS 2025)**
  * **O que faz:** transforma a imagem numa sequência de números e pede a um modelo de linguagem pré-treinado (como os usados em chatbots) para prever o próximo píxel. Trabalha por blocos da imagem.
  * **Vantagem:** os autores indicam resultados melhores do que codecs clássicos e neuronais em fotografias a cores (Kodak, CLIC).
  * **Desvantagem:** exige muita memória e cálculo.

---

## 2. Modelos por grupos e escalas (paralelos)

Dividem a imagem em partes e preveem **muitos píxeis ao mesmo tempo**.

* **L3C (*Learned Lossless Image Compression*)**
  * **O que faz:** cria representações cada vez mais pequenas (aprendidas) da imagem. Guarda primeiro a mais pequena e usa a rede para prever a camada seguinte de uma só vez, até ao tamanho original.
  * **Vantagem:** rápido, mesmo em imagens grandes.

* **LC-FDNet**
  * **O que faz:** decompõe a imagem em sub-imagens e comprime **de grosso para fino**. Primeiro codifica as zonas de baixa frequência (suaves) e usa-as como ajuda para codificar as zonas de alta frequência (detalhes e arestas). A 1.ª sub-imagem é comprimida por um codificador convencional.
  * **Vantagem:** bom equilíbrio entre velocidade e compressão.

* **LFC-UNet e LC-TMNet (2024)**
  * **O que fazem:** foram feitos para **imagens médicas** (como TAC). O *LFC-UNet* divide a imagem em sub-imagens e usa uma rede em forma de "U" para prever cada uma. O *LC-TMNet* usa uma segmentação em árvore, com blocos de tamanho variável, e permite escolher entre compressão mais rápida ou mais forte.
  * **Vantagem:** rápidos e eficazes em exames médicos.

* **FMT (*Fixed-step Multiscale Tree*, 2026)**
  * **O que faz:** organiza a imagem em níveis, do grosso para o fino. Cada píxel novo é previsto a partir de píxeis já descodificados à volta dele (por exemplo, 4 vizinhos). Os píxeis de um mesmo passo não dependem uns dos outros, por isso a GPU trata-os todos em paralelo.
  * **Vantagem:** descodifica uma imagem de qualquer tamanho num **número fixo de passos**.
  * **Cuidado:** é uma pré-publicação recente (um só autor), sem revisão por pares que tenhamos conseguido confirmar.

---

## 3. Modelos híbridos e adaptativos

* **DLPR (*Deep Lossy Plus Residual coding*, 2024)**
  * **O que faz:** uma rede comprime a imagem **com perdas**. Depois, uma segunda rede comprime **sem perdas** a diferença para a imagem original (o resíduo).
  * **Vantagem:** resultados entre os melhores dos métodos neuronais, com velocidade razoável.

* **CALLIC (*Content Adaptive Learning for Lossless Image Compression*, AAAI 2025)**
  * **O que faz:** parte de uma rede pré-treinada e ajusta uma pequena parte dela **a cada imagem** que vai comprimir. Os ajustes são comprimidos e enviados junto com a imagem.
  * **Vantagem:** adapta-se bem a imagens fora do comum.
  * **Cuidado:** não confundir com o CALIC clássico.

* **Preditores neuronais locais (MLP / RBF)**
  * **O que fazem:** redes muito pequenas que olham só para os píxeis vizinhos (por exemplo, 4 a 12) para calcular o píxel atual.
  * **Vantagem:** são leves e correm num processador normal (CPU).

---

## Resumo rápido

| Se procura... | Algoritmos | Porquê? |
| :--- | :--- | :--- |
| **Máxima compressão** (sem pressa) | **PixelCNN++**, **P²-LLM** | Analisam cada píxel com muito rigor estatístico. |
| **Velocidade** em imagens grandes | **L3C**, **FMT**, **LC-FDNet** | Preveem muitos píxeis em paralelo. |
| **Exames médicos** | **LFC-UNet**, **LC-TMNet** | Feitos para imagens médicas em tons de cinzento. |
| **Poucos recursos** (só CPU) | **Preditores MLP locais** | Redes minúsculas, rápidas e fáceis de implementar. |
| **Imagens muito específicas** | **CALLIC**, **DLPR** | Adaptam-se ao conteúdo ou refinam um resíduo. |

---

## Conclusões para a nossa fonte (`dev.tiff`)

**O que já sabemos**

* **Volume:** a `dev.tiff` tem 16 252 928 píxeis ($22\times512^2 + 10\times1024^2$). Nos modelos autorregressivos, cada píxel exige uma passagem pela rede, tanto a comprimir como a descomprimir.
* **Ficheiro de desenvolvimento:** a `dev.tiff` é o ficheiro de teste. Uma rede treinada nele ficaria ajustada a ele e daria resultados otimistas. Precisaríamos de outro conjunto de imagens para treinar.
* **Pesos da rede:** ou fazem parte do descodificador (e temos de os treinar) ou vão no ficheiro (como no CALLIC). Isto pesa em páginas de apenas 262 144 ou 1 048 576 bytes.
* ***Strips* de 8 ou 16 linhas:** limitam o contexto vertical dos modelos autorregressivos. Os métodos multiescala precisam de altura suficiente: numa *strip* de 8 linhas só há 3 divisões ao meio possíveis.
* **Exatidão:** a rede tem de dar as mesmas probabilidades no codificador e no descodificador, o que dificulta usar números decimais.

**O que falta medir** (ainda são hipóteses)

* Se um preditor muito pequeno (MLP local) reduz a entropia do resíduo face ao MED (LOCO-I) e ao GAP (CALIC). Só então justifica ir mais longe.

**Conclusão:** não é prioridade para a primeira versão do codec. Os algoritmos de contexto (LOCO-I, CALIC) são mais simples, rápidos e testáveis com o que já temos. Se quisermos explorar redes neuronais mais tarde, o ponto de partida mais realista é um **preditor local pequeno em CPU**, medido contra o MED e o GAP.
