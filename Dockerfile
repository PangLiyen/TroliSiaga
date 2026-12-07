FROM python:3.12-slim
# Libraries OpenCV needs.
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv

WORKDIR /srv
COPY pyproject.toml uv.lock .python-version README.md ./
RUN uv sync --frozen --no-dev
COPY app app
COPY docs docs
COPY config.yaml ./

RUN useradd --create-home troli && mkdir data && chown troli data
USER troli

# One process only: live updates are held in memory.
CMD ["sh", "-c", "exec .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers"]
