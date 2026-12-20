"""
Template matching por blocos (ideia do JBIG2: pattern matching & substitution).

A imagem e cortada em blocos B x B. Cada bloco novo entra num dicionario e
vai em bruto para a stream; cada bloco repetido vai como um indice. E um
LZ78 a duas dimensoes, com frases de tamanho fixo.

Tres modos por bloco:

    literal   flag 0 : bloco novo, B*B bytes em bruto (entra no dicionario)
    exacto    flag 10: indice de um bloco igual, so o indice
    refinado  flag 11: indice do bloco mais parecido + B*B bytes de residuo
                       (so com tol > 0 -- ver aviso abaixo)

Avisos
------
* `tol = 0` (omissao) exige igualdade exacta. Funciona em texto digitalizado
  limpo, line art e mapas; num scan com ruido quase nenhum bloco repete e o
  codec nao ganha nada.
* O modo refinado NAO encolhe o payload sozinho -- um residuo ocupa tantos
  bytes como um literal. O que ele faz e baixar a *entropia* do payload
  (residuos quase todos a zero). So compensa encadeado com `ans` ou `lzma`.
* A procura do melhor bloco e O(blocos x candidatos). Com `tol > 0` usa
  baldes pela media do bloco e corta em `max_cand`.

Formato do modelo:
    uint  n_simbolos_originais
    uint  width
    uint  block
    byte  tol
"""

from __future__ import annotations

from typing import Dict, List, Tuple

try:
    import numpy as _np
except ImportError:                      # o pacote continua a funcionar sem numpy
    _np = None

from .base import BaseCodec, BaseModel, get_uint, put_uint
from .bitio import BitReader, BitWriter
from ._image import geometry

BLOCK_DEFAULT = 8
MAX_CAND = 64


def _canvas(data: bytes, width: int, height: int, block: int) -> Tuple[bytearray, int, int]:
    """Copia os dados para uma tela multipla de `block` nas duas dimensoes."""
    cols = (width + block - 1) // block * block
    rows = (height + block - 1) // block * block
    buf = bytearray(cols * rows)
    for y in range(height):
        linha = data[y * width:(y + 1) * width]          # a ultima pode ser curta
        buf[y * cols:y * cols + len(linha)] = linha
    return buf, cols, rows


def _todos_os_blocos(buf: bytearray, cols: int, rows: int, block: int):
    """Todos os blocos de uma vez, em ordem (by, bx): array (n_blocos, B*B).

    Usa reshape/swapaxes em vez de um ciclo por bloco -- o trabalho passa
    todo para dentro do numpy.
    """
    a = _np.frombuffer(bytes(buf), dtype=_np.uint8).reshape(rows, cols)
    return (a.reshape(rows // block, block, cols // block, block)
             .swapaxes(1, 2)
             .reshape(-1, block * block))


def _dicionario(blocos, block: int):
    """Indices do dicionario por ordem de primeira aparicao (estilo LZ78).

    Devolve (idx_dic, e_literal, n_antes):
        idx_dic    indice do bloco no dicionario
        e_literal  True no bloco que o estreia
        n_antes    tamanho do dicionario imediatamente antes deste bloco
    """
    v = _np.ascontiguousarray(blocos).view(
        _np.dtype((_np.void, blocos.shape[1]))).reshape(-1)
    _, primeiro, inverso = _np.unique(v, return_index=True, return_inverse=True)
    inverso = inverso.reshape(-1)
    ordem = _np.argsort(primeiro)                 # dicionario por 1a aparicao
    rank = _np.empty_like(ordem)
    rank[ordem] = _np.arange(ordem.size)
    idx_dic = rank[inverso]
    e_literal = _np.zeros(v.size, dtype=bool)
    e_literal[primeiro] = True
    n_antes = _np.cumsum(e_literal) - e_literal
    return idx_dic, e_literal, n_antes


def _get_block(buf: bytearray, cols: int, by: int, bx: int, block: int) -> bytes:
    out = bytearray(block * block)
    for r in range(block):
        off = (by * block + r) * cols + bx * block
        out[r * block:(r + 1) * block] = buf[off:off + block]
    return bytes(out)


def _put_block(buf: bytearray, cols: int, by: int, bx: int, block: int, tile: bytes) -> None:
    for r in range(block):
        off = (by * block + r) * cols + bx * block
        buf[off:off + block] = tile[r * block:(r + 1) * block]


class TemplateModel(BaseModel):
    """Geometria da imagem + tamanho do bloco (o dicionario e implicito)."""

    __slots__ = ("length", "width", "height", "block", "tol")

    def __init__(self, length: int, width: int, block: int = BLOCK_DEFAULT,
                 tol: int = 0) -> None:
        self.length = length
        self.width, self.height = geometry(length, width)
        self.block = block
        self.tol = tol

    @classmethod
    def from_data(cls, data: bytes, width: int | None = None,
                  block: int = BLOCK_DEFAULT, tol: int = 0, **params) -> "TemplateModel":
        return cls(len(data), width or 0, block, tol)

    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> Tuple["TemplateModel", int]:
        length, offset = get_uint(data, offset)
        width, offset = get_uint(data, offset)
        block, offset = get_uint(data, offset)
        tol = data[offset]
        return cls(length, width, block, tol), offset + 1

    def to_bytes(self) -> bytes:
        return (put_uint(self.length) + put_uint(self.width)
                + put_uint(self.block) + bytes([self.tol]))

    def grelha(self) -> Tuple[int, int]:
        """(blocos por linha, blocos por coluna)."""
        b = self.block
        return ((self.width + b - 1) // b, (self.height + b - 1) // b)


class TemplateCodec(BaseCodec):
    name = "template"
    codec_id = 12
    model_cls = TemplateModel

    def __init__(self, width: int | None = None, block: int = BLOCK_DEFAULT,
                 tol: int = 0, max_cand: int = MAX_CAND, **params) -> None:
        if block < 2:
            raise ValueError("block tem de ser >= 2")
        if not 0 <= tol <= 255:
            raise ValueError("tol tem de estar entre 0 e 255")
        super().__init__(width=width, block=block, tol=tol, **params)
        self.max_cand = max_cand

    # -- largura do indice: igual nos dois sentidos -----------------------
    @staticmethod
    def _index_bits(n: int) -> int:
        return (n - 1).bit_length() if n > 1 else 0

    def encode_payload(self, data: bytes, model: TemplateModel) -> bytes:
        if _np is not None and not model.tol:
            return self._encode_rapido(data, model)      # caminho numpy
        return self._encode_lento(data, model)

    # -- caminho numpy: so para tol == 0 ----------------------------------
    def _encode_rapido(self, data: bytes, model: TemplateModel) -> bytes:
        """Igual ao `_encode_lento`, bit a bit, mas com os blocos e o
        dicionario calculados de uma vez pelo numpy.

        So serve com `tol == 0`: com refinamento um bloco pode nao entrar no
        dicionario, e nesse caso a decisao depende da ordem -- o que obriga
        ao ciclo sequencial.
        """
        b = model.block
        buf, cols, rows = _canvas(data, model.width, model.height, b)
        if not buf:
            return b""
        blocos = _todos_os_blocos(buf, cols, rows, b)
        idx_dic, e_literal, n_antes = _dicionario(blocos, b)

        bw = BitWriter()
        brutos = blocos.tobytes()
        passo = b * b
        idx_l = idx_dic.tolist()
        lit_l = e_literal.tolist()
        ant_l = n_antes.tolist()
        bits = self._index_bits
        for i, literal in enumerate(lit_l):
            if literal:
                bw.write_bit(0)
                bw.write_bytes(brutos[i * passo:(i + 1) * passo])
            else:
                bw.write_bit(1)
                bw.write_bit(0)
                bw.write_bits(idx_l[i], bits(ant_l[i]))
        return bw.getvalue()

    def _encode_lento(self, data: bytes, model: TemplateModel) -> bytes:
        b = model.block
        buf, cols, rows = _canvas(data, model.width, model.height, b)
        bw = BitWriter()
        dic: Dict[bytes, int] = {}
        tiles: List[bytes] = []
        baldes: Dict[int, List[int]] = {}
        tol = model.tol

        for by in range(rows // b):
            for bx in range(cols // b):
                tile = _get_block(buf, cols, by, bx, b)
                nbits = self._index_bits(len(tiles))
                idx = dic.get(tile)

                if idx is not None:                      # ---- exacto
                    bw.write_bit(1)
                    bw.write_bit(0)
                    bw.write_bits(idx, nbits)
                    continue

                if tol:                                  # ---- refinado
                    chave = sum(tile) // (b * b) >> 3
                    melhor, melhor_custo = -1, None
                    cands = baldes.get(chave, ())[-self.max_cand:]
                    if cands and _np is not None:
                        alvo = _np.frombuffer(tile, dtype=_np.uint8).astype(_np.int16)
                        ref = _np.frombuffer(b"".join(tiles[k] for k in cands),
                                             dtype=_np.uint8).astype(_np.int16)
                        custos = _np.abs(ref.reshape(len(cands), -1) - alvo).sum(1)
                        k = int(custos.argmin())
                        melhor, melhor_custo = cands[k], int(custos[k])
                    else:
                        for cand in cands:
                            ref = tiles[cand]
                            custo = sum(abs(p - q) for p, q in zip(tile, ref))
                            if melhor_custo is None or custo < melhor_custo:
                                melhor, melhor_custo = cand, custo
                    if melhor >= 0 and melhor_custo <= tol * b * b:
                        bw.write_bit(1)
                        bw.write_bit(1)
                        bw.write_bits(melhor, nbits)
                        ref = tiles[melhor]
                        bw.write_bytes(bytes((p - q) & 0xFF for p, q in zip(tile, ref)))
                        continue

                # ---- literal
                bw.write_bit(0)
                bw.write_bytes(tile)
                dic[tile] = len(tiles)
                if tol:
                    baldes.setdefault(sum(tile) // (b * b) >> 3, []).append(len(tiles))
                tiles.append(tile)

        return bw.getvalue()

    def decode_payload(self, payload: bytes, model: TemplateModel) -> bytes:
        b = model.block
        cols = (model.width + b - 1) // b * b
        rows = (model.height + b - 1) // b * b
        buf = bytearray(cols * rows)
        br = BitReader(payload)
        tiles: List[bytes] = []

        for by in range(rows // b):
            for bx in range(cols // b):
                nbits = self._index_bits(len(tiles))
                if br.read_bit():                        # repetido
                    refinado = br.read_bit()
                    idx = br.read_bits(nbits)
                    ref = tiles[idx]
                    if refinado:
                        tile = bytes((q + r) & 0xFF for q, r in zip(ref, br.read_bytes(b * b)))
                    else:
                        tile = ref
                else:                                    # literal
                    tile = br.read_bytes(b * b)
                    tiles.append(tile)
                _put_block(buf, cols, by, bx, b, tile)

        out = bytearray(model.width * model.height)
        for y in range(model.height):
            out[y * model.width:(y + 1) * model.width] = buf[y * cols:y * cols + model.width]
        return bytes(out[:model.length])


# ---------------------------------------------------------------------------
# diagnostico: vale a pena?
# ---------------------------------------------------------------------------
def cobertura(data: bytes, width: int, block: int = BLOCK_DEFAULT,
              tol: int = 0) -> dict:
    """Fraccao de blocos que sao repeticoes de um bloco ja visto.

    Corre isto antes de usar o codec: `repetidos` perto de 0 quer dizer que o
    template matching nao tem nada a ganhar nestas imagens.
    """
    w, h = geometry(len(data), width)
    buf, cols, rows = _canvas(data, w, h, block)
    total = (rows // block) * (cols // block)
    if _np is not None and total:
        blocos = _todos_os_blocos(buf, cols, rows, block)
        _, e_literal, _ = _dicionario(blocos, block)
        distintos = int(e_literal.sum())
        exactos = total - distintos
        vistos = range(distintos)                 # so interessa o tamanho
    else:
        vistos_set: Dict[bytes, int] = {}
        exactos = 0
        for by in range(rows // block):
            for bx in range(cols // block):
                tile = _get_block(buf, cols, by, bx, block)
                if tile in vistos_set:
                    exactos += 1
                else:
                    vistos_set[tile] = 1
        vistos = vistos_set
    return {
        "blocos": total,
        "distintos": len(vistos),
        "repetidos": exactos / total if total else 0.0,
        "bytes_dicionario": len(vistos) * block * block,
        "bytes_originais": len(data),
    }