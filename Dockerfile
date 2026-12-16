FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DB_PATH=/data/nuckelavee.db \
    DP_MAP_PATH=/app/profiles/zwh-820wi-v3.dp-map.json

WORKDIR /app

# Create non-root runtime user and persistent volume mount point
RUN groupadd -r nuckelavee && useradd -r -g nuckelavee nuckelavee \
    && mkdir -p /data && chown -R nuckelavee:nuckelavee /data /app

COPY pyproject.toml README.md /app/
COPY src /app/src
COPY profiles /app/profiles
COPY config /app/config

RUN pip install --no-cache-dir .

USER nuckelavee

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=4)" || exit 1

CMD ["nuckelavee", "serve", "--host", "0.0.0.0", "--port", "8080"]
