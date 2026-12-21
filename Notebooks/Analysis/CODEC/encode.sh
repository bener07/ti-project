#!/usr/bin/env bash
# Comprime uma textura TIFF de 8 bits.
#   Uso: ./encode.sh entrada.tiff saida.opw [-v]
set -euo pipefail
cd "$(dirname "$0")"

MARCA=".codec_pronto"        # ficheiro escondido: marca que a preparacao ja correu
msg() { printf '%s\n' "$*" >&2; }

# --- interpretador de Python -------------------------------------------------
if command -v python3 >/dev/null 2>&1; then PY=python3
elif command -v python >/dev/null 2>&1; then PY=python
else msg "erro: Python nao encontrado no PATH"; exit 1; fi

# --- fases 1 e 2: so na primeira execucao ------------------------------------
if [ ! -f "$MARCA" ]; then

    # fase 1: pasta codec ou codec.zip
    if [ -d codec ]; then
        msg "pasta 'codec' encontrada."
    elif [ -f codec.zip ]; then
        msg "a descomprimir codec.zip ..."
        if command -v unzip >/dev/null 2>&1; then
            unzip -q -o codec.zip
        else
            "$PY" -c "import zipfile; zipfile.ZipFile('codec.zip').extractall('.')"
        fi
        [ -d codec ] || { msg "erro: codec.zip nao continha a pasta 'codec'"; exit 1; }
        msg "codec.zip descomprimido."
    else
        msg "erro: pasta 'codec' e ficheiro 'codec.zip' não encontrados"
        exit 1
    fi

    # fase 2: dependencias
    if [ -f requirements.txt ]; then
        msg ""
        msg "O codec precisa destes pacotes:"
        grep -v '^[[:space:]]*#' requirements.txt | grep -v '^[[:space:]]*$' \
            | sed 's/^/   - /' >&2
        msg ""
        printf 'Instalar agora? [s/N] ' >&2
        if exec 3</dev/tty 2>/dev/null; then
            read -r resp <&3 || resp=""   # terminal, mesmo com o stdin redirecionado
            exec 3<&-
        else
            read -r resp || resp=""       # sem terminal: le do stdin
        fi
        case "${resp:-}" in
            [sSyY]*)
                "$PY" -m pip install -r requirements.txt \
                    || msg "aviso: a instalacao falhou; a continuar na mesma."
                ;;
            *) msg "instalacao ignorada; a continuar." ;;
        esac
    else
        msg "aviso: requirements.txt nao encontrado."
    fi

    : > "$MARCA"
    msg "preparacao concluida (apague $MARCA para a repetir)."
    msg ""
fi

# --- fase 3: comprimir -------------------------------------------------------
if [ "$#" -lt 2 ]; then
    msg "uso: $0 entrada.tiff saida.opw [-v]"
    exit 2
fi
exec "$PY" -m codec.main -c "$@"