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
    PYTHONPATH=/app \
    PYTHON_KEYRING_BACKEND=filmkit.serve.colab_keyring.FileKeyring \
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

# 官方 Colab 命令行工具：演播台「启动算力」直接申请 GPU，不需要浏览器。
# 一次性 OAuth 授权的令牌通过 FileKeyring 持久化在数据卷（/data/filmkit/.filmkit_serve/colab-cli/keyring.json），
# 镜像里仅建软链接与占位目录，不含任何凭证；运行时启动前也会自动补建软链接指向的目标目录。
RUN pip install --no-cache-dir google-colab-cli \
    && mkdir -p /root/.config /data/filmkit/.filmkit_serve/colab-cli \
    && ln -s /data/filmkit/.filmkit_serve/colab-cli /root/.config/colab-cli

RUN mkdir -p /data/filmkit/assets /data/filmkit/configs /data/filmkit/films /data/filmkit/.filmkit_serve
WORKDIR /data/filmkit
VOLUME ["/data/filmkit"]

EXPOSE 8765

HEALTHCHECK --interval=20s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8765/health || exit 1

ENTRYPOINT ["python", "/app/make_film.py", "serve", "--host", "0.0.0.0", "--port", "8765"]
