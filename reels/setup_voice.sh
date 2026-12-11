#!/usr/bin/env bash
# Install the pinned Russian Irina voice and its matching configuration.
set -euo pipefail

directory=${1:?Usage: bash reels/setup_voice.sh MODEL_DIRECTORY}
mkdir -p -- "$directory"
temporary=$(mktemp "$directory/.irina-download.XXXXXXXX")
trap 'rm -f -- "$temporary"' EXIT

revision=b955d4c0b44d917ff51af8cd5710545f874ccc54
base="https://huggingface.co/rhasspy/piper-voices/resolve/$revision/ru/ru_RU/irina/medium"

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

install_file ru_RU-irina-medium.onnx 4b728cb782e535c3042df35a7f29c08a720e72ceb3ad681d5bc786db4011fadd
install_file ru_RU-irina-medium.onnx.json f525573fbc96f2f8c07cb4a1299496bd1aee3b807c81a27f408a6a282310491f
