#!/bin/bash
# Stage 4 of a Piper voice (tutorials/voice): the finished training as a Piper voice, the two files Aurora takes.
#
#   bash export.sh <name> <language_REGION> [checkpoint]
#   bash export.sh deniz tr_TR                -> out/tr_TR-deniz-medium.onnx + .onnx.json
#
# Default checkpoint: the training's last one. Pick an earlier, better one by listening (tutorials/voice).
set -euo pipefail
name=$1; locale=$2
run=~/piper-train/runs/$name
ckpt=${3:-$(ls -t "$run"/lightning_logs/*/checkpoints/*.ckpt | head -1)}
here=$(cd "$(dirname "$0")" && pwd)
voice="$locale-$name-medium"
mkdir -p "$here/out"
. ~/piper1-gpl/.venv/bin/activate
python -m piper.train.export_onnx --checkpoint "$ckpt" --output-file "$here/out/$voice.onnx"
cp "$run/config.json" "$here/out/$voice.onnx.json"
echo "$here/out/$voice.onnx and $voice.onnx.json from $ckpt"
