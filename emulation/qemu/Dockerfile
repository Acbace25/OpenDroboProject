# OpenDroboProject Tier 4 Builder: Compiles upstream QEMU 9.2.0 with our 4 custom
# Marvell Drobo machines (`drobo-armada-xp`, `drobo-armada-xp-amp`, `drobo-armada-385`,
# `drobo-kirkwood`) and all 10 reverse-engineered peripheral C drivers!
#
# Build from repository root:
#   docker build -f emulation/qemu/Dockerfile -t opendrobo-qemu-armada-xp .
#
# Verify all 4 machines are registered:
#   docker run --rm opendrobo-qemu-armada-xp qemu-system-arm -M help | grep drobo-

FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git build-essential ninja-build pkg-config \
      python3 python3-venv python3-tomli libglib2.0-dev libpixman-1-dev \
      zlib1g-dev libfdt-dev flex bison && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /build
RUN git clone --depth 1 --branch v9.2.0 https://gitlab.com/qemu-project/qemu.git /build/qemu

# Drop all 11 OpenDrobo Marvell Armada XP / 385 / Kirkwood C/H drivers into upstream QEMU hw/arm/
COPY emulation/qemu/hw/arm/ /build/qemu/hw/arm/

# Register all 10 Drobo Marvell C files in hw/arm/meson.build AND allow byte-width EHCI opreg/port
# accesses (GCC compiles Drobo U-Boot 2009.08 packed struct ehci_hcor reads as LDRB!)
RUN python3 -c '\
from pathlib import Path; \
p = Path("/build/qemu/hw/arm/meson.build"); \
txt = p.read_text(); \
snippet = """\narm_ss.add(files(\n  \x27drobo_armada_xp.c\x27,\n  \x27armada_xp_mbus.c\x27,\n  \x27armada_xp_mpic.c\x27,\n  \x27armada_xp_timers.c\x27,\n  \x27armada_xp_twsi.c\x27,\n  \x27armada_xp_gpio_soc.c\x27,\n  \x27armada_xp_mvxor.c\x27,\n  \x27armada_xp_mvsata.c\x27,\n  \x27armada_xp_spi.c\x27,\n  \x27armada_xp_pcie_usb3380.c\x27,\n))\n"""; \
assert "drobo_armada_xp.c" not in txt; \
p.write_text(txt + snippet); \
ehci = Path("/build/qemu/hw/usb/hcd-ehci.c"); \
es = ehci.read_text(); \
es = es.replace( \
    "    .valid.min_access_size = 4,\n    .valid.max_access_size = 4,", \
    "    .valid.min_access_size = 1,\n    .valid.max_access_size = 4,\n    .impl.min_access_size = 4,\n    .impl.max_access_size = 4,", \
); \
ehci.write_text(es)'

WORKDIR /build/qemu
RUN ./configure --target-list=arm-softmmu --disable-werror --disable-docs --disable-gtk --disable-sdl \
      --enable-fdt=system --extra-cflags=-Wno-discarded-qualifiers && \
    ninja -C build qemu-system-arm && \
    cp build/qemu-system-arm /usr/local/bin/qemu-system-arm && \
    rm -rf /build/qemu

WORKDIR /workspace
CMD ["qemu-system-arm", "-M", "drobo-armada-xp", "-h"]
