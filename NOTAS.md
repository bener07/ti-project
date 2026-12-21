# Notas para relatório
Nesta fase de implementação tentou-se minimizar ao máximo os _bpps_ (bits por píxel). Foi então proposta uma pipeline que:
 1. diminui-se a entropia da imagem através de preditores (CALIC, Filtro de Wiener e MED). O filtro de wiener revelou-se extremamente útil para esta redução
 2. Codifica-se os erros de predição para reduzir os bits por píxel e alcançar assim uma taxa de compressão mais baixa possível sem recorrer a perda de dados

# Pipelines
Apesar de simples a pipeline, revelou-se mais complicado achar a combinação ideal para baixar a entropia. Eis as pipelines de algoritmos implementadas
- LZWA (para indicar que o nosso codec escolhe no caso de muita semelhança (ainda não temos um critério para isso))
- Wiener + ANS (para dizer que o ans funciona bem com este preditor)
- Wiener + OPEW + rANS
- Wiener + OPEW + rANS + LZWA ()