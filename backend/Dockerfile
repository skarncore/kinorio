FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Контекст сборки — корень репозитория: так VERSION попадает в образ.
COPY backend/requirements.txt ./
# PyPI напрямую с провайдера не открывается (DPI режет TLS), поэтому по
# умолчанию — зеркало. Переопределяется: --build-arg PIP_INDEX_URL=...
ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
RUN pip install --no-cache-dir --index-url "$PIP_INDEX_URL" -r requirements.txt

COPY VERSION ./VERSION
COPY backend/app ./app
COPY backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY scripts ./scripts

RUN mkdir -p /data

ENV DATA_DIR=/data

# Preview-контейнер (D-108): только он получает ffmpeg и /media:ro.
# Образ api/worker остаётся лёгким, без ffmpeg.
FROM base AS preview
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
CMD ["python", "-m", "app.preview_worker"]

# Основной образ api/web/worker — последний stage, поэтому он же default.
FROM base AS api
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
