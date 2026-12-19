# FretForge – Self-Hosting-Image
#   CPU (Standard):  docker build -t fretforge .
#   NVIDIA-GPU:      docker build -t fretforge --build-arg TORCH_INDEX=https://download.pytorch.org/whl/cu124 .
FROM python:3.12-slim

ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
ARG TORCH_VERSION=2.5.1

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TORCH_HOME=/models \
    FRETFORGE_WORKDIR=/data

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg libsndfile1 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Torch zuerst (großer, selten geänderter Layer), passend zur Hardware
RUN pip install --index-url ${TORCH_INDEX} torch==${TORCH_VERSION} torchaudio==${TORCH_VERSION} \
 && pip install "demucs==4.0.1"

COPY pyproject.toml README.md ./
COPY fretforge ./fretforge
RUN pip install .

# Demucs-Modell schon beim Bauen laden -> läuft danach komplett offline
RUN python -c "from demucs.pretrained import get_model; get_model('htdemucs_6s')"

RUN useradd -m -u 1000 fretforge && mkdir -p /data && chown -R fretforge /data /models
USER fretforge

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')" || exit 1
CMD ["fretforge", "serve", "--host", "0.0.0.0", "--port", "8000"]
