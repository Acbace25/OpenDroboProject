# OpenDrobo Virtual Drobo 5N Appliance (OBR1 + Tier 1 MSP430 PMU Sim + R/W NBD)
# Build from repository root:
#   docker build -f dashboard/web/Dockerfile.virtual-drobo -t opendrobo-virtual-5n:latest .
# Run (with persistent pool storage):
#   docker run -d --name virtual-drobo -v obr1_pool:/data/pool -p 5000:5000 -p 5001:5001 -p 10810:10810 opendrobo-virtual-5n:latest

FROM python:3.12-alpine

LABEL org.opencontainers.image.title="OpenDrobo Virtual Drobo 5N Appliance" \
      org.opencontainers.image.description="Software-defined Drobo 5N backed by OpenBeyondRAID v1 (OBR1), Tier 1 MSP430 PMU simulator, and R/W NBD (GPL-3.0)" \
      org.opencontainers.image.source="https://github.com/Acbace25/OpenDroboProject" \
      org.opencontainers.image.licenses="GPL-3.0-only"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN adduser -D -u 10001 opendrobo && mkdir -p /data/pool && chown -R opendrobo:opendrobo /data

WORKDIR /app

COPY LICENSE ./
COPY beyondraid/ ./beyondraid/
COPY emulation/ ./emulation/
COPY tools/ ./tools/
COPY devices/drobo-5n/firmware/pmu/PMU_Full_v307a.txt ./devices/drobo-5n/firmware/pmu/PMU_Full_v307a.txt

RUN chown -R opendrobo:opendrobo /app
USER opendrobo

VOLUME ["/data/pool"]
EXPOSE 5000 5001 5002/udp 10810

CMD ["python3", "emulation/virtual_drobo.py", "--host", "0.0.0.0", "--dir", "/data/pool", "--nbd-port", "10810"]
