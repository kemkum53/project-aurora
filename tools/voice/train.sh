#!/bin/bash
# Stage 3 of a Piper voice (tutorials/voice): train it, on Linux or WSL with an NVIDIA GPU, from the clips check.py
# kept and a checkpoint to start from (a "warm start": hours instead of days).
#
#   bash train.sh <name> <epochs> <warm start .ckpt> [espeak voice] [batch]
#   bash train.sh deniz 2000 ~/ckpt/lessac-medium.ckpt tr 16
#
# Needs piper1-gpl with its training extras in ~/piper1-gpl/.venv (tutorials/voice, step 3). The clips are copied
# to the Linux disk first (reading a Windows drive from WSL is many times slower). Run it again after a stop: it
# goes on from the last checkpoint. Then: bash export.sh <name> <language_REGION>
set -euo pipefail
name=$1; epochs=$2; warm=$3; espeak=${4:-tr}; batch=${5:-16}
here=$(cd "$(dirname "$0")" && pwd)
src=$here/data/$name
data=~/piper-train/data/$name; run=~/piper-train/runs/$name
. ~/piper1-gpl/.venv/bin/activate
mkdir -p "$data/wav" "$run"
cp -u "$src"/wav/*.wav "$data/wav/"
cp "$src/metadata.clean.csv" "$data/metadata.csv"
cd "$run"
last=$(ls -t lightning_logs/*/checkpoints/last.ckpt 2>/dev/null | head -1 || true)
if [ -n "$last" ]; then start=(--ckpt_path "$last"); else start=(--model.warmstart_ckpt "$warm"); fi
exec python -m piper.train fit \
  --data.voice_name "$name" --data.csv_path "$data/metadata.csv" --data.audio_dir "$data/wav" \
  --model.sample_rate 22050 --data.espeak_voice "$espeak" --data.cache_dir ~/piper-train/cache/$name \
  --data.config_path "$run/config.json" --data.batch_size "$batch" --data.num_workers 6 \
  --trainer.max_epochs "$epochs" --trainer.accelerator gpu --trainer.devices 1 \
  "${start[@]}"
