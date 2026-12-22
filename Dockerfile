FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14

LABEL org.opencontainers.image.title="kindle-novel-bridge" \
      org.opencontainers.image.description="Self-hosted OPDS server that downloads web novels with lightnovel-crawler and serves EPUBs to KOReader." \
      org.opencontainers.image.licenses="GPL-3.0-or-later" \
      org.opencontainers.image.source="https://github.com/SilentJMA/kindle-novel-bridge" \
      org.opencontainers.image.url="https://github.com/SilentJMA/kindle-novel-bridge"

RUN apt-get update && apt-get install -y --no-install-recommends \
        fonts-dejavu-core=2.37-8 \
        gcc=4:14.2.0-1 \
        libzstd-dev=1.5.7+dfsg-1+deb13u1 \
        python3-dev=3.13.5-1 \
    && pip install --no-cache-dir \
        "lightnovel-crawler==4.14.0" \
        "typer==0.29.5" \
        "fastapi==0.168.3" \
        "uvicorn==0.58.0" \
    && apt-get purge -y gcc python3-dev \
    && apt-get autoremove -y \
    && rm -rf /var/lib/apt/lists/*

COPY server.py /app/server.py
COPY ui /app/ui

ENV NBR_DATA=/data PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8765

WORKDIR /data
CMD ["uvicorn", "--host", "0.0.0.0", "--port", "8765", "--app-dir", "/app", "server:app"]
