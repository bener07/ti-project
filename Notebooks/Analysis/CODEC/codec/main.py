"""
Compressor sem perdas para texturas monocromaticas de 8 bits.

    modo 0:  Wiener -> OpeW -> rANS
    modo 1:  LZMA2 directo sobre a imagem (escolhido quando da menos bytes)

Formato do ficheiro comprimido:

    b"OPW1"            assinatura
    byte  modo         0 = rANS, 1 = LZMA
    modo 0: WienerModel.to_bytes() + OpeW.to_bytes() + payload rANS
    modo 1: uint32 n_pixeis + uint32 largura + byte preset + payload LZMA2 raw

Uso:
    python -m Analysis.Codecs.codec -c entrada.tiff saida.opw
    python -m Analysis.Codecs.codec -d saida.opw recuperado.tiff
"""

from __future__ import annotations

import argparse
import lzma as liblzma          # stdlib; ver nota sobre o nome lzma.py no fim
import sys

import numpy as np
from tifffile import TiffFile, imwrite

try:                                   # corrido como modulo: python -m CODEC.codec
    from .wiener import WienerModel
    from .opew import OpeW
    from .rans import codificar as rans_codificar, DescodificadorRANS
except ImportError:                    # corrido directamente: python codec.py
    from wiener import WienerModel
    from opew import OpeW
    from rans import codificar as rans_codificar, DescodificadorRANS

MAGIC = b"OPW1"
MODO_RANS, MODO_LZMA = 0, 1
PRESET = 6


def _filtros(preset: int):
    return [{"id": liblzma.FILTER_LZMA2, "preset": preset}]


# ---------------------------------------------------------------------------
# compressao
# ---------------------------------------------------------------------------
def comprimir(filename: str, verbose: bool = False) -> bytes:
    with TiffFile(filename) as t:
        if len(t.pages) != 1:
            raise ValueError(f"esperava 1 pagina, o ficheiro tem {len(t.pages)}")
        img = t.pages[0].asarray()

    if img.ndim != 2:
        raise ValueError(f"esperava imagem 2-D, recebi shape {img.shape}")
    if img.dtype != np.uint8:
        raise ValueError(f"esperava 8 bits por pixel, recebi {img.dtype}")

    raw = np.ascontiguousarray(img, dtype=np.uint8).tobytes()
    n = img.size

    # --- modo 0: Wiener -> OpeW -> rANS
    wm = WienerModel.from_data(raw, width=img.shape[1])     # coeficientes do Wiener
    modelo = OpeW.ajustar(raw, wm)                          # parametros do OpeW
    inicio, freq = modelo.probabilidades(raw, wm)           # distribuicao de cada pixel
    corpo = wm.to_bytes() + modelo.to_bytes() + rans_codificar(inicio, freq)
    m0 = MAGIC + bytes([MODO_RANS]) + corpo

    entropia = float((16 - np.log2(freq)).mean())           # entropia cruzada do modelo

    # --- modo 1: LZMA2 directo
    lm = (MAGIC + bytes([MODO_LZMA])
          + n.to_bytes(4, "big") + img.shape[1].to_bytes(4, "big") + bytes([PRESET])
          + liblzma.compress(raw, format=liblzma.FORMAT_RAW, filters=_filtros(PRESET)))

    escolhido, modo = (lm, "LZMA") if len(lm) < len(m0) else (m0, "rANS")

    if verbose:
        comp_medio = 8 * len(escolhido) / n
        print(f"modo escolhido        : {modo}")
        print(f"comprimento medio     : {comp_medio:.4f} bits/pixel")
        print(f"entropia cruzada OpeW : {entropia:.4f} bits/pixel")
        if modo == "rANS":
            print(f"redundancia relativa  : {100 * (comp_medio / entropia - 1):.3f} %")
        print(f"rANS {len(m0)} B   |   LZMA {len(lm)} B")

    return escolhido


# ---------------------------------------------------------------------------
# descompressao
# ---------------------------------------------------------------------------
def descomprimir(filename: str, verbose: bool = False) -> tuple[np.ndarray, int]:
    with open(filename, "rb") as f:
        dados = f.read()

    if dados[:4] != MAGIC:
        raise ValueError("ficheiro invalido: assinatura OPW1 em falta")
    modo = dados[4]
    off = 5

    if modo == MODO_LZMA:
        n = int.from_bytes(dados[off:off + 4], "big")
        largura = int.from_bytes(dados[off + 4:off + 8], "big")
        preset = dados[off + 8]
        raw = liblzma.decompress(dados[off + 9:], format=liblzma.FORMAT_RAW,
                                 filters=_filtros(preset))
        img = np.frombuffer(raw[:n], np.uint8).reshape(-1, largura)

    elif modo == MODO_RANS:
        wm, off = WienerModel.parse(dados, off)
        modelo, off = OpeW.parse(dados, off)
        est = modelo.estado(wm)
        d = DescodificadorRANS(dados[off:])
        I = np.zeros((wm.height, wm.width), np.int64)       # pixeis ja descodificados
        for y in range(wm.height):
            est.linha(y, I)                                 # parte que so usa linhas de cima
            linha = [0] * wm.width
            for x in range(wm.width):
                dist, pint = est.pixel(x, linha)            # distribuicao deste pixel
                v = d.descodificar(dist)
                linha[x] = v
                est.registar(x, v, pint)                    # guarda o erro v - pint
            est.fim_linha()
            I[y] = linha
        img = I.ravel()[:wm.length].astype(np.uint8).reshape(-1, wm.width)

    else:
        raise ValueError(f"modo desconhecido: {modo}")

    if verbose:
        print(f"modo {'LZMA' if modo == MODO_LZMA else 'rANS'}, "
              f"imagem {img.shape[0]}x{img.shape[1]}")
    return img, modo


# ---------------------------------------------------------------------------
# linha de comandos
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="codec",
        description="Comprime e descomprime texturas monocromaticas de 8 bits "
                    "com filtro de Wiener, modelo estatistico OpeW e rANS ou LZMA.")
    ap.add_argument("entrada")
    ap.add_argument("saida")
    ap.add_argument("-v", "--verbose", action="store_true")
    modo = ap.add_mutually_exclusive_group(required=True)
    modo.add_argument("-c", "--compress", action="store_true")
    modo.add_argument("-d", "--decompress", action="store_true")
    args = ap.parse_args(argv)

    try:
        if args.compress:
            dados = comprimir(args.entrada, args.verbose)
            with open(args.saida, "wb") as f:
                f.write(dados)
        else:
            img, _modo = descomprimir(args.entrada, args.verbose)
            imwrite(args.saida, img)
    except Exception as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())