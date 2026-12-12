#!/usr/bin/env bash
# Supertonic 3, F2. https://huggingface.co/Supertone/supertonic-3/blob/3cadd1ee6394adea1bd021217a0e650ede09a323/LICENSE
set -euo pipefail

directory=${1:?Usage: bash reels/setup_voice.sh MODEL_DIRECTORY}
mkdir -p "$directory/onnx" "$directory/voice_styles"
temporary=$(mktemp "$directory/.supertonic-download.XXXXXXXX")
trap 'rm -f -- "$temporary"' EXIT

revision=3cadd1ee6394adea1bd021217a0e650ede09a323
base="https://huggingface.co/Supertone/supertonic-3/resolve/$revision"

install_file() {
    local name=$1 digest=$2 path="$directory/$1"
    if [[ -f "$path" ]] && printf '%s  %s\n' "$digest" "$path" | sha256sum --check --status; then
        return
    fi
    curl --fail --show-error --silent --location --retry 3 --retry-all-errors \
        --connect-timeout 20 --max-time 240 --output "$temporary" "$base/$name"
    if ! printf '%s  %s\n' "$digest" "$temporary" | sha256sum --check --status; then
        echo "SHA-256 mismatch: $name" >&2
        exit 1
    fi
    mv -f -- "$temporary" "$path"
}

install_file onnx/duration_predictor.onnx c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db
install_file onnx/text_encoder.onnx c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff
install_file onnx/tts.json 42078d3aef1cd43ab43021f3c54f47d2d75ceb4e75f627f118890128b06a0d09
install_file onnx/unicode_indexer.json 9bf7346e43883a81f8645c81224f786d43c5b57f3641f6e7671a7d6c493cb24f
install_file onnx/vector_estimator.onnx 883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c
install_file onnx/vocoder.onnx 085de76dd8e8d5836d6ca66826601f615939218f90e519f70ee8a36ed2a4c4ba
install_file voice_styles/F2.json 7c722c6a72707b1a77f035d67f0d1351ba187738e06f7683e8c72b1df3477fc6
