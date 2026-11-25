# Stage 1: synthetic clips of the wake word (Piper voices and the LibriTTS-R generator), CPU only.
FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends git build-essential && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir torch torchaudio --index-url https://download.pytorch.org/whl/cpu
# the package needs the repository's piper_train folder, which its wheel leaves out
RUN git clone -q --depth 1 -b v3.2.0 https://github.com/rhasspy/piper-sample-generator /opt/psg \
 && pip install --no-cache-dir /opt/psg soundfile scipy
ENV PYTHONPATH=/opt/psg
WORKDIR /work
COPY gen.py /tools/gen.py
ENTRYPOINT ["python", "/tools/gen.py"]
