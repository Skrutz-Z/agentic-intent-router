# Optional container image. Default: core deps only (hash-verified); the app then uses the
# built-in hashing embedder. Build with --build-arg WITH_ML=1 to add sentence-transformers
# (CPU torch) for better offline routing accuracy.
FROM python:3.12-slim

ARG WITH_ML=0
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HUB_DISABLE_TELEMETRY=1

WORKDIR /app
RUN useradd --create-home --uid 10001 appuser

COPY requirements.lock requirements-ml.txt ./
RUN pip install --require-hashes --no-deps -r requirements.lock \
 && if [ "$WITH_ML" = "1" ]; then \
      pip install --index-url https://download.pytorch.org/whl/cpu torch==2.15.0 \
      && pip install -r requirements-ml.txt ; \
    fi

COPY app ./app
COPY scripts ./scripts
COPY policies ./policies
COPY data/demo_records.json ./data/demo_records.json
COPY config.yaml ./

RUN mkdir -p /app/data /app/.cache && chown -R appuser:appuser /app/data /app/.cache
USER appuser

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/status')" || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
