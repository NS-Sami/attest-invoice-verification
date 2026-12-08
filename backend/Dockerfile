# syntax=docker/dockerfile:1
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

# tesseract is what lets a scanned document be grounded. Without it the
# pipeline still runs — every value simply arrives unverifiable and is routed
# to a human, which is the correct degradation.
RUN apt-get update && apt-get install -y --no-install-recommends \
      tesseract-ocr \
      libtesseract-dev \
      curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml ./
RUN pip install --upgrade pip && pip install ".[dev]"

COPY . .

# Never run as root.
RUN useradd --create-home --uid 10001 attest \
    && mkdir -p /data/documents \
    && chown -R attest:attest /app /data
USER attest

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -fsS http://localhost:8000/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
