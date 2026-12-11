# OpenDrobo Web Dashboard v2.0 — Minimal Zero-Dependency Container
# Build from repository root:
#   docker build -f dashboard/web/Dockerfile -t opendrobo-dashboard:latest .
# Run (host networking required on Linux for UDP 5002 LAN Drobo discovery):
#   docker run -d --name opendrobo --restart unless-stopped --network host opendrobo-dashboard:latest

FROM python:3.12-alpine

LABEL org.opencontainers.image.title="OpenDrobo Web Dashboard" \
      org.opencontainers.image.description="Self-hosted zero-cloud control center for Drobo 5N/5N2/5D/B800fs (GPL-3.0)" \
      org.opencontainers.image.source="https://github.com/Acbace25/OpenDroboProject" \
      org.opencontainers.image.licenses="GPL-3.0-only"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OPENDROBO_PORT=8085

RUN adduser -D -u 10001 opendrobo

WORKDIR /app

# Copy only the minimal stdlib runtime modules needed by OpenDrobo Web Dashboard v2.0
COPY LICENSE ./
COPY beyondraid/ ./beyondraid/
COPY dashboard/web/ ./dashboard/web/
COPY dashboard/reference/tsak/ ./dashboard/reference/tsak/
COPY tools/ ./tools/

RUN chown -R opendrobo:opendrobo /app
USER opendrobo

EXPOSE 8085

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8085/api/info', timeout=3)" || exit 1

CMD ["python3", "dashboard/web/opendrobo_web.py", "--lan", "--no-browser", "--port", "8085"]
