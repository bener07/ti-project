"""Testes de roundtrip (encode -> decode) para todos os codecs."""

from __future__ import annotations

import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from losslesscodecs import CODECS, decode, get_codec                      # noqa: E402
from losslesscodecs.analysis import entropy                               # noqa: E402

WIDTH = 64
HEIGHT = 48


def datasets():
    rnd = random.Random(1234)
    gradient = bytes(((x * 3 + y * 5) & 0xFF) for y in range(HEIGHT) for x in range(WIDTH))
    smooth = bytes(
        max(0, min(255, 128 + int(60 * ((x / WIDTH) - 0.5)) + int(40 * ((y / HEIGHT) - 0.5))))
        for y in range(HEIGHT) for x in range(WIDTH)
    )
    noisy = bytes(
        max(0, min(255, g + rnd.randint(-6, 6))) for g in smooth
    )
    flat = bytes([200]) * (WIDTH * HEIGHT)
    blocks = bytes(
        (0 if ((x // 8) + (y // 8)) % 2 else 255) for y in range(HEIGHT) for x in range(WIDTH)
    )
    return {
        "vazio": b"",
        "um byte": b"\x7f",
        "texto": (b"abracadabra " * 40) + b"the quick brown fox jumps over the lazy dog",
        "repetitivo": b"AAAAAAAAAABBBBBBBBBB" * 50,
        "aleatorio": bytes(rnd.randrange(256) for _ in range(2000)),
        "poucos simbolos": bytes(rnd.choice(b"\x00\x01\x02") for _ in range(1500)),
        "gradiente": gradient,
        "suave": smooth,
        "ruidoso": noisy,
        "constante": flat,
        "xadrez": blocks,
        "linha parcial": smooth[:WIDTH * 7 + 13],
    }


def test_all():
    names = sorted(set(CODECS.values()), key=lambda c: c.codec_id)
    failures = []
    for cls in names:
        for label, data in datasets().items():
            codec = cls(width=WIDTH) if "width" in cls.__init__.__code__.co_varnames else cls()
            try:
                stream = codec.encode(data)
                back = codec.decode(stream)
                assert isinstance(stream, bytes) and isinstance(back, bytes)
                assert back == data, "conteudo diferente"
                assert decode(stream) == data, "decode automatico falhou"
                # modelo: dados -> objecto -> bytes -> objecto
                model = codec.build_model(data)
                blob = model.to_bytes()
                model2, off = type(model).parse(blob)
                assert off == len(blob), "parse nao consumiu todo o modelo"
                assert model2.to_bytes() == blob, "serializacao nao e estavel"
            except Exception as exc:                       # pragma: no cover
                failures.append(f"{cls.name:>8} / {label:<16}: {type(exc).__name__}: {exc}")
    assert not failures, "\n" + "\n".join(failures)


def test_sizes():
    """Sanidade: os codecs de dicionario tem de ganhar em dados repetitivos."""
    data = b"AAAAAAAAAABBBBBBBBBB" * 200
    for name in ("lzw", "lz78", "lzma"):
        assert len(get_codec(name).encode(data)) < len(data) / 4, name


def test_prediction_reduces_entropy():
    """Sanidade: a predicao tem de baixar a entropia numa imagem suave."""
    data = bytes(
        max(0, min(255, 128 + int(60 * ((x / WIDTH) - 0.5)) + int(20 * ((y / HEIGHT) - 0.5))))
        for y in range(HEIGHT) for x in range(WIDTH)
    )
    h0 = entropy(data)
    for name in ("locoi", "calic", "png"):
        residuals = get_codec(name, width=WIDTH).encode(data)
        assert entropy(residuals) < h0, f"{name}: {entropy(residuals):.3f} >= {h0:.3f}"


if __name__ == "__main__":
    test_all()
    test_sizes()
    test_prediction_reduces_entropy()
    print("todos os testes passaram")
