#!/usr/bin/env bash
# Install the exact Denis model and config used in the approved voice demo.
set -euo pipefail

directory=${1:?Usage: bash reels/setup_voice.sh MODEL_DIRECTORY}
mkdir -p -- "$directory"
temporary=$(mktemp "$directory/.denis-download.XXXXXXXX")
trap 'rm -f -- "$temporary"' EXIT

revision=b955d4c0b44d917ff51af8cd5710545f874ccc54
base="https://huggingface.co/rhasspy/piper-voices/resolve/$revision/ru/ru_RU/denis/medium"

install_file() {
    local name=$1 digest=$2 path="$directory/$1"
    if [[ -f "$path" ]] && printf '%s  %s\n' "$digest" "$path" | sha256sum --check --status; then
        return
    fi
    curl --fail --show-error --silent --location --retry 3 --retry-all-errors \
        --connect-timeout 20 --max-time 180 --output "$temporary" "$base/$name"
    if ! printf '%s  %s\n' "$digest" "$temporary" | sha256sum --check --status; then
        echo "SHA-256 mismatch: $name" >&2
        exit 1
    fi
    mv -f -- "$temporary" "$path"
}

install_file ru_RU-denis-medium.onnx 879bc365cb14d1380e3f5ed6044162ccf54c99f6161871569b7f830aec3ce841
install_file ru_RU-denis-medium.onnx.json 5891b94580ae739a8cdc5d17591db6800333f85164d13599aca893883d99b9eb
