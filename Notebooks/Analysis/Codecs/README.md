# losslesscodecs

Módulo de codecs de compressão **sem perdas**, todos com a mesma estrutura de
classes. Cada `encode` recebe uma stream de bytes e devolve outra stream de
bytes **auto-contida** (cabeçalho/modelo + dados comprimidos), pelo que o
resultado pode ser analisado como se fosse um ficheiro carregado do disco.

```
MAGIC "LC" | codec_id | versão | modelo serializado | payload
```

## Interface comum

Todos os codecs expõem exactamente as quatro funções pedidas:

| função | o que faz |
|---|---|
| `Model.from_data(data, **params)` | dados em bruto → objecto (análise) |
| `Model.parse(blob, offset)` | **parsing**: bytes → objecto |
| `Model.to_bytes()` | objecto → bytes (reversível por `parse`) |
| `Codec.encode(data)` / `Codec.decode(stream)` | bytes ↔ bytes |

```python
from losslesscodecs import get_codec, decode

codec  = get_codec("huffman")
stream = codec.encode(open("dados.bin","rb").read())   # tudo incluído
assert codec.decode(stream) == open("dados.bin","rb").read()
assert decode(stream) == codec.decode(stream)          # detecta o codec pelo cabeçalho

model      = codec.build_model(dados)      # dados   -> objecto
blob       = model.to_bytes()              # objecto -> bytes
model2, _  = type(model).parse(blob)       # bytes   -> objecto
```

## Codecs

| nome | classe | tipo | notas |
|---|---|---|---|
| `huffman` | `HuffmanCodec` | entrópico | códigos canónicos; só os comprimentos vão no cabeçalho; sem símbolo EOF |
| `ans` (`asn`) | `ANSCodec` | entrópico | rANS estático, 12 bits de escala; chega mais perto da entropia que Huffman |
| `lz78` | `LZ78Codec` | dicionário | tokens (índice, byte), índice de largura crescente |
| `lzw` | `LZWCodec` | dicionário | largura 9→`max_bits` (16 por omissão) |
| `lzma` | `LZMACodec` | dicionário + rangecoder | `lzma` da stdlib, filtro LZMA2 RAW |
| `mtf` | `MTFCodec` | transformada | Move-To-Front; mesmo tamanho, entropia muito menor |
| `png` | `PNGFilterCodec` | preditivo | filtros None/Sub/Up/Average/Paeth, escolhidos por linha |
| `locoi` | `LOCOICodec` | preditivo | preditor MED (andar de descorrelação do LOCO-I) |
| `calic` | `CALICCodec` | preditivo | GAP + cancelamento de bias com 512 contextos |
| `jpegls` | `JPEGLSCodec` | preditivo + entrópico | T.87 completo: MED, 365 contextos, Golomb-Rice, run mode |

### Transformadas vs. compressores

`png`, `locoi`, `calic` e `mtf` são **transformadas**: o payload tem o mesmo
tamanho do input, mas com entropia de ordem 0 muito mais baixa. São para
encadear com um codificador entrópico:

```python
from losslesscodecs import get_codec
res = get_codec("calic", width=512).encode(img)   # resíduos
out = get_codec("ans").encode(res)                # entropia
```

`huffman`, `ans`, `lz78`, `lzw`, `lzma` e `jpegls` reduzem mesmo o número de
bytes.

### Codecs de imagem

Aceitam `width` (número de colunas, 8 bits/pixel, 1 componente). Sem `width`
os dados são tratados como uma única linha. A última linha pode estar
incompleta. `png` aceita ainda `bpp` (bytes por pixel) e `ftype` (filtro
fixo); `calic` aceita `bias=False` para desligar a correcção de bias.

```python
get_codec("jpegls", width=512).encode(raw)
```

## Análise

```python
from losslesscodecs.analysis import entropy, histogram, print_report
print_report(dados, width=512)
```

```
original: 65536 bytes, entropia = 7.6746 bits/simbolo
codec          bytes   ratio  bits/simb  H(saida)
huffman        63630   1.030      7.767    7.9699
...
jpegls         33218   1.973      4.055    7.9196
calic          65546   1.000      8.001    3.9700
```

## CLI

```
python -m losslesscodecs list
python -m losslesscodecs encode jpegls imagem.raw out.lc --width 512
python -m losslesscodecs decode out.lc recuperado.raw
python -m losslesscodecs report imagem.raw --width 512
```

## Testes

```
python losslesscodecs/tests/test_roundtrip.py      # ou: pytest losslesscodecs/tests
```

## Notas de implementação

* O JPEG-LS é fiel ao T.87 na estrutura (quantificação dos gradientes,
  actualização de A/B/C/N com RESET, mapeamento alternativo do erro, run mode
  com o array J, contextos 365/366), mas o contentor é o deste pacote, não o
  do JPEG — o roundtrip é garantido, a interoperabilidade com um
  descodificador de referência não.
* O CALIC implementa apenas o modo contínuo (sem o modo binário).
* Fronteiras da vizinhança causal (iguais nos dois sentidos): primeira linha
  `b=c=d=0`; primeira coluna `a=c=b`; última coluna `d=b`; `ww` replica `a`
  quando `x<2`.
