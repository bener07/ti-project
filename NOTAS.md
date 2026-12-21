# Notas para relatório
Nesta fase de implementação tentou-se minimizar ao máximo os _bpps_ (bits por píxel). Foi então proposta uma pipeline que:
 1. diminui-se a entropia da imagem através de preditores (CALIC, Filtro de Wiener e MED). O filtro de wiener revelou-se extremamente útil para esta redução
 2. Codifica-se os erros de predição para reduzir os bits por píxel e alcançar assim uma taxa de compressão mais baixa possível sem recorrer a perda de dados

# Pipelines
Apesar de simples a pipeline, revelou-se mais complicado achar a combinação ideal para baixar a entropia. Eis as pipelines de algoritmos implementadas
## CALIC + ANS
O CALIC, apesar de computacionalmente mais pesado que o MED ou o FELICS, é um ótimo preditor. Remove dependências lineares entre píxeis e permite reduzir a entropia da fonte. O ANS trata de codificar o resultado com base numa tabela probabilística geral reduzindo os bps para uma média de: 5.846 ± <calculado>

## Weiner + LZMA -> 5.763 bps ± <calculado>
O filtro de Wiener trata-se de um filtro linear óptimo para estimar um sinal limpo a partir de uma medição ruídosa. É útil como preditor para ter em conta os ruídos e minimizando o erro quadrático médio. O lzma ajuda a reduzir ligeiramente os bps, mas o filtro de Wiener é o que mais baixa os bps tendo a melhor taxa de compressão como preditor/filtro

## Wiener + Lzma + ANS -> 5.776 ± <calculado>