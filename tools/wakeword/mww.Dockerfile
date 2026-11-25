# microWakeWord (microcontrollers: the ESP32 voice satellite): spectrogram features and training on an NVIDIA GPU
# (docker run --gpus all). The clips are stage 1's (gen.py); see tutorials/wake-word, stage 4.
FROM tensorflow/tensorflow:2.18.0-gpu
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends git libsndfile1 ffmpeg && rm -rf /var/lib/apt/lists/*
# audio-metadata from the fork the project's notebook uses (the release pins an old attrs)
RUN pip install --no-cache-dir "git+https://github.com/whatsnowplaying/audio-metadata@d4ebb238e6a401bb1a5aaaac60c9e2b3cb30929f" \
 && git clone -q https://github.com/kahrendt/microWakeWord /opt/mww && cd /opt/mww && git checkout -q 4665173 \
 && pip install --no-cache-dir -e /opt/mww soundfile librosa "datasets<4" "tensorflow[and-cuda]==2.18.0"
COPY mww_features.py /tools/mww_features.py
WORKDIR /data
