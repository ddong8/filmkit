# Stage 1: Build React + TypeScript + Tailwind frontend
FROM node:22-alpine AS web-builder
WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# Stage 2: Runtime (Python + FFmpeg with libass + CJK fonts + FastAPI/Uvicorn)
FROM python:3.12-slim AS runtime
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    FILMKIT_ROOT=/data/filmkit

RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg \
        fonts-noto-cjk \
        fontconfig \
        ca-certificates \
        curl \
    && fc-cache -fv \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY . /app
COPY --from=web-builder /src/filmkit/serve/web_dist /app/filmkit/serve/web_dist

RUN pip install --no-cache-dir \
        pyyaml \
        edge-tts \
        fastapi \
        "uvicorn[standard]" \
        python-multipart

RUN mkdir -p /data/filmkit/assets /data/filmkit/configs /data/filmkit/films /data/filmkit/.filmkit_serve
WORKDIR /data/filmkit
VOLUME ["/data/filmkit"]

EXPOSE 8765

HEALTHCHECK --interval=20s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8765/health || exit 1

ENTRYPOINT ["python", "/app/make_film.py", "serve", "--host", "0.0.0.0", "--port", "8765"]
