"""
CLI minima:

    python -m losslesscodecs list
    python -m losslesscodecs encode huffman entrada.bin saida.lc
    python -m losslesscodecs decode saida.lc recuperado.bin
    python -m losslesscodecs report entrada.raw --width 512
"""

from __future__ import annotations

import argparse
import sys

from . import CODECS, decode, get_codec
from .analysis import print_report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="losslesscodecs")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="lista os codecs disponiveis")

    p = sub.add_parser("encode")
    p.add_argument("codec")
    p.add_argument("src")
    p.add_argument("dst")
    p.add_argument("--width", type=int, default=None)

    p = sub.add_parser("decode")
    p.add_argument("src")
    p.add_argument("dst")

    p = sub.add_parser("report")
    p.add_argument("src")
    p.add_argument("--width", type=int, default=None)

    args = ap.parse_args(argv)

    if args.cmd == "list":
        for name in sorted(CODECS):
            print(f"{name:<10} {CODECS[name].__name__}")
        return 0

    if args.cmd == "encode":
        data = open(args.src, "rb").read()
        codec = get_codec(args.codec, width=args.width) if args.width else get_codec(args.codec)
        out = codec.encode(data)
        open(args.dst, "wb").write(out)
        print(f"{len(data)} -> {len(out)} bytes ({len(data) / max(1, len(out)):.3f}x)")
        return 0

    if args.cmd == "decode":
        out = decode(open(args.src, "rb").read())
        open(args.dst, "wb").write(out)
        print(f"{len(out)} bytes escritos")
        return 0

    if args.cmd == "report":
        data = open(args.src, "rb").read()
        print_report(data, width=args.width) if args.width else print_report(data)
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
