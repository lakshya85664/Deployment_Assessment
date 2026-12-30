# Build verifier resolves the pinned tag to a registry digest and passes BASE_IMAGE.
ARG BASE_IMAGE=python:3.13.9-slim
FROM ${BASE_IMAGE}
ARG APP_VERSION=1.0.0
ENV APP_VERSION=${APP_VERSION} PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 MODEL_MODE=local LANGSMITH_TRACING=false TRACE_DIR=/app/traces TIKTOKEN_CACHE_DIR=/app/tokenizer
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && mkdir -p /app/traces /app/tokenizer \
    && python -c "import tiktoken; tiktoken.get_encoding('o200k_base')" \
    && groupadd --gid 10001 appgroup \
    && useradd --uid 10001 --gid 10001 --no-create-home appuser \
    && chown -R 10001:10001 /app/traces /app/tokenizer
COPY src /app/src
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=3 CMD ["python","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz',timeout=3).read()"]
STOPSIGNAL SIGTERM
CMD ["python","-m","uvicorn","src.api:app","--host","0.0.0.0","--port","8000","--no-access-log","--no-proxy-headers","--timeout-graceful-shutdown","35"]
