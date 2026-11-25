# Stages 2-3: augmentation, features and training with openWakeWord's own trainer, on an NVIDIA GPU
# (docker run --gpus all). The versions are the ones openWakeWord's training notebook pins.
FROM pytorch/pytorch:2.1.2-cuda12.1-cudnn8-runtime
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends git wget libsndfile1 ffmpeg && rm -rf /var/lib/apt/lists/*
RUN git clone -q https://github.com/dscripka/openWakeWord /opt/oww && cd /opt/oww && git checkout -q 368c037 \
 && pip install --no-cache-dir -e /opt/oww \
 && pip install --no-cache-dir mutagen==1.47.0 torchinfo==1.8.0 torchmetrics==1.2.0 speechbrain==0.5.14 \
    audiomentations==0.33.0 torch-audiomentations==0.11.0 acoustics==0.2.6 pronouncing==0.2.0 datasets==2.14.6 \
    deep-phonemizer==0.0.19 pyyaml soundfile "numpy<2" "scipy<1.12" \
    tensorflow-cpu==2.8.1 tensorflow_probability==0.16.0 onnx_tf==1.10.0 onnx==1.14.0 "protobuf>=3.20,<4"
# the feature models the trainer loads from its package folder
RUN d=/opt/oww/openwakeword/resources/models && mkdir -p $d && for f in embedding_model melspectrogram; do \
      for x in onnx tflite; do wget -q -O $d/$f.$x https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/$f.$x; done; done
# train.py imports a clip generator even when it does not generate; stage 1 made the clips, so a stub is enough
RUN mkdir -p /opt/nogen && printf 'def generate_samples(*a, **k):\n    raise SystemExit("clips come from gen.py (stage 1)")\n' > /opt/nogen/generate_samples.py
COPY prepare.py /tools/prepare.py
WORKDIR /data
