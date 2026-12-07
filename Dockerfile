FROM python:3.13-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /build
COPY . .
RUN pip install --no-cache-dir .

FROM python:3.13-slim

ARG APP_VERSION=dev

ENV APP_VERSION=$APP_VERSION \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MERCHANT_AGENT_DATA_DIR=/data \
    MERCHANT_AGENT_STATE_DIR=/data/state \
    MERCHANT_AGENT_OUTPUT_DIR=/data/runs

COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

RUN useradd --uid 1000 --create-home appuser \
 && install -d -m 0755 -o appuser -g appuser /data

USER appuser
WORKDIR /home/appuser/app
COPY --from=builder --chown=appuser:appuser /build .

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=3)"

ENTRYPOINT ["merchant-agent-api"]
