# Stage 1: Build React + TypeScript + Tailwind frontend
FROM node:22-alpine AS web-builder
WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# Stage 2: Runtime (Python + FFmpeg with libass + CJK fonts + OpenCV headless + FastAPI/Uvicorn)
FROM python:3.12-slim AS runtime
ARG FILMKIT_VERSION=3.5.0
ARG FILMKIT_GIT_SHA=unknown
LABEL org.opencontainers.image.title="filmkit Studio" \
      org.opencontainers.image.version="${FILMKIT_VERSION}" \
      org.opencontainers.image.revision="${FILMKIT_GIT_SHA}"
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app \
    PYTHON_KEYRING_BACKEND=filmkit.serve.colab_keyring.FileKeyring \
    FILMKIT_ROOT=/data/filmkit \
    FILMKIT_COLAB_CLI_DIR=/data/filmkit/.filmkit_serve/colab-cli \
    FILMKIT_VERSION=${FILMKIT_VERSION} \
    FILMKIT_GIT_SHA=${FILMKIT_GIT_SHA}

RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg \
        fonts-noto-cjk \
        fontconfig \
        ca-certificates \
        curl \
        libglib2.0-0 \
    && fc-cache -fv \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 先安装依赖以最大化利用 Docker 层缓存（修改业务代码不再击穿 pip install 层）
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# 仅复制运行必需文件（核心库已解耦 scripts/gen_storyboard，不再把历史脚本与前端源码打进镜像）
COPY make_film.py /app/make_film.py
COPY filmkit/ /app/filmkit/
COPY scripts/setup_permanent_gpu.sh /app/scripts/setup_permanent_gpu.sh
COPY scripts/gen_storyboard.py /app/scripts/gen_storyboard.py
COPY --from=web-builder /src/filmkit/serve/web_dist /app/filmkit/serve/web_dist

# 创建非 root 运行用户，同时为 /root 与 /home/filmkit 补建 colab-cli 数据卷软链接
RUN groupadd --gid 1000 filmkit \
    && useradd --uid 1000 --gid 1000 --create-home --shell /bin/bash filmkit \
    && mkdir -p /root/.config /home/filmkit/.config /data/filmkit/assets /data/filmkit/configs /data/filmkit/films /data/filmkit/.filmkit_serve/colab-cli \
    && ln -s /data/filmkit/.filmkit_serve/colab-cli /root/.config/colab-cli \
    && ln -s /data/filmkit/.filmkit_serve/colab-cli /home/filmkit/.config/colab-cli \
    && chown -R 1000:1000 /app /home/filmkit /data/filmkit

USER 1000:1000
WORKDIR /data/filmkit
VOLUME ["/data/filmkit"]

EXPOSE 8765

HEALTHCHECK --interval=20s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8765/health || exit 1

ENTRYPOINT ["python", "/app/make_film.py", "serve", "--host", "0.0.0.0", "--port", "8765"]
