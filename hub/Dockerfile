# The hub's pages (web/, React): built here, so the hub machine needs no Node.js. Only the built files go on.
FROM node:22-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund --loglevel=error
COPY web/ ./
RUN npm run build:hub

FROM debian:trixie-slim

# Standard library Python plus Pillow (images from tools), cryptography (the secret vault and ADP), websockets
# (ADP devices) and ffmpeg (the phone's recorded speech). Built from the repository root (docker-compose.yml)
# so the adp, stt and lang packages come along.
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-pil python3-cryptography python3-websockets \
    python3-pip ffmpeg ca-certificates \
 && rm -rf /var/lib/apt/lists/*
# Speech recognition in the hub (packages/stt): faster-whisper on the CPU; models go to /state/models.
RUN pip install --no-cache-dir --break-system-packages "faster-whisper>=1.1"

ENV PYTHONUNBUFFERED=1 HF_HUB_DISABLE_TELEMETRY=1
WORKDIR /app
COPY hub/app/ ./
COPY packages/adp/adp/ ./adp/
COPY packages/stt/aurora_stt.py ./
COPY packages/plugin/aurora_plugin.py ./
COPY packages/lang/aurora_lang.py ./
COPY packages/lang/locales/ ./locales/
COPY packages/wakewords/ ./wakewords/
COPY --from=web /web/dist/hud ./web/hud
COPY --from=web /web/dist/settings ./web/settings
CMD ["python3", "main.py"]
