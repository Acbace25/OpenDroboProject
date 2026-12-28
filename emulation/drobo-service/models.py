"""Complete Legacy Drobo Hardware & BeyondRAID Model Registry (All 24 Profiles: 19 Released + 5 Unreleased).

Purely focused on authentic legacy Drobo hardware (I2C PCA9555 LED expanders, SoC GPIOs,
TI MSP430 PMU UART2, thermal curves, DDService hex serial product IDs, and Legacy BeyondRAID
Layout Major 1/2/3 geometries). Deliberately independent of OpenBeyondRAID (OBR1/OBR2).

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LegacyDroboHardwareProfile:
    key: str
    display_name: str
    codename: str
    bays: int
    interface: str          # "NAS", "DAS", "iSCSI", "Bridge"
    soc: str
    pmu_mcu: str            # "MSP430F2252", "MSP430F2272", "None"
    layout_major: int       # 1 (DAS/FS), 2 (5N/5N2/B810n), 3 (B1200i PQStripe)
    ddservice_hex_id: str   # 3-hex-digit serial product ID from DDService.exe @ 0x004cf0e0
    released: bool = True
    has_msata: bool = False
    i2c_bay_led_bus: int = 1
    i2c_bay_led_addr: int = 0x20
    i2c_blue_led_bus: int = 0
    i2c_blue_led_addr: int = 0x21
    i2c_bay_pwr_bus: int = 1
    i2c_bay_pwr_addr: int = 0x23
    gpio_activity_led: int = 26
    gpio_power_red: int = 28      # Live-verified on real 5N Debian 13 (active-HIGH)
    gpio_pmu_panic: int = 32      # Active-LOW on AC power loss (running on 18650 battery)
    gpio_power_green: int = 35    # Live-verified on real 5N Debian 13 (active-HIGH)
    gpio_power_btn: int = 40      # Active-HIGH PowerDownReq (requires PMU `K` handshake at boot!)
    gpio_msata_detect: int = 56
    gpio_msata_power: int = 66
    pmu_uart_dev: str = "/dev/ttyS2"
    pmu_uart_baud: int = 38400
    notes: str = ""


# Exact 10-Blue-LED mapping verified from VXI2 `bspBlueLedMap` (PCA9555 @ TWSI0 0x21, active-HIGH)
BSP_BLUE_LED_MAP: tuple[int, ...] = (0, 4, 1, 5, 2, 6, 3, 7, 8, 9)


LEGACY_DROBO_MODELS: dict[str, LegacyDroboHardwareProfile] = {
    # --- Armada XP (MV78460, MSP430F2252) ---
    "5n": LegacyDroboHardwareProfile(
        "5n", "Drobo 5N", "Shockwave 1.0", 5, "NAS", "Marvell Armada XP MV78460 (1.2 GHz)",
        "MSP430F2252", 2, "01A", has_msata=True,
        notes="Primary mainline Debian 13 (george-debian-drobo-5n) & 17-LED I2C/GPIO/PMU target.",
    ),
    "5n2": LegacyDroboHardwareProfile(
        "5n2", "Drobo 5N2", "Baymax 1.0", 5, "NAS", "Marvell Armada XP MV78460 Rev2 (1.6 GHz)",
        "MSP430F2252", 2, "023", has_msata=True,
        notes="Dual-GbE NAS; same PCA9555 + MSP430F2252 bus layout as 5N.",
    ),
    "5d": LegacyDroboHardwareProfile(
        "5d", "Drobo 5D", "BumbleBee 1.0", 5, "DAS", "Marvell Armada XP MV78460",
        "MSP430F2252", 1, "017", has_msata=True,
        notes="USB 3.0 (PLX USB3380) + dual Thunderbolt 1 (Intel DSL3510L).",
    ),
    "5d3": LegacyDroboHardwareProfile(
        "5d3", "Drobo 5D3", "Marvin 1.0", 5, "DAS", "Marvell Armada XP MV78460 (2 GB DRAM)",
        "MSP430F2252", 1, "026", has_msata=True,
        notes="USB-C + dual Thunderbolt 3 DAS (live-verified 'Detected board Marvin 1.0' in QEMU 9.2.0).",
    ),
    # --- Armada XP (MV78130..MV78460, MSP430F2252 / MSP430F2272) ---
    "mini": LegacyDroboHardwareProfile(
        "mini", "Drobo Mini", "Wheems", 4, "DAS", "Marvell Armada XP (MV78130-460)",
        "MSP430F2252", 1, "019", has_msata=True,
        notes="4-bay 2.5-inch portable USB 3.0 + Thunderbolt DAS (UBWH = Wheems).",
    ),
    "5c": LegacyDroboHardwareProfile(
        "5c", "Drobo 5C", "Bev 1.0", 5, "DAS", "Marvell Armada XP (MV78130-460)",
        "MSP430F2272", 1, "021",
        notes="5-bay USB-C DAS (Family B MSP430F2272; live-verified VxWorks 6.8 WIND 2.13 banner in QEMU 9.2.0!).",
    ),
    "gen3": LegacyDroboHardwareProfile(
        "gen3", "Drobo Gen3 (4-Bay)", "Bender 1.0", 4, "DAS", "Marvell Armada XP (MV78130-460)",
        "MSP430F2272", 1, "01D",
        notes="4-bay USB 3.0 DAS sharing release.Drobo4D VxWorks firmware family (Family B MSP430F2272).",
    ),
    "8d": LegacyDroboHardwareProfile(
        "8d", "Drobo 8D", "Gerty 1.0", 8, "DAS", "Marvell Armada XP MV78460 (2 GB DRAM)",
        "MSP430F2272", 1, "022", has_msata=True,
        notes="8-bay Thunderbolt 3 DAS (DroboTBT PCIe ID 0x38444452 '8D'; live-verified 'Detected board Gerty 1.0' in QEMU 9.2.0).",
    ),
    "b810n": LegacyDroboHardwareProfile(
        "b810n", "Drobo B810n", "Kryten 1.0", 8, "NAS", "Marvell Armada XP MV78460",
        "MSP430F2272", 2, "020",
        notes="8-bay Dual-GbE NAS (UBKR = Kryten; live-verified Linux 3.2.58-2 + Kryten 1.0 in QEMU 9.2.0).",
    ),
    "b810i": LegacyDroboHardwareProfile(
        "b810i", "Drobo B810i", "Heatwave 1.0", 8, "iSCSI", "Marvell Armada XP MV78460",
        "MSP430F2272", 1, "01C",
        notes="8-bay iSCSI SAN (UBHW = Heatwave; live-verified 'Detected board Heatwave 1.0' in QEMU 9.2.0).",
    ),
    # --- Marvell Discovery Innovation (MV78100/MV78200) & Orion (88F5182) ---
    "fs": LegacyDroboHardwareProfile(
        "fs", "Drobo FS", "Bishop", 5, "NAS", "Marvell Discovery Innovation MV78100",
        "MSP430F2132", 1, "007",
        notes="5-bay Gigabit NAS (Linux 2.6.22.18 + VxWorks 6.3).",
    ),
    "profs": LegacyDroboHardwareProfile(
        "profs", "Drobo ProFS", "Fugitoid", 8, "NAS", "Marvell Discovery Innovation MV78200 (1.2 GHz Dual ARM926EJ-S)",
        "MSP430F2132", 1, "009",
        notes="8-bay Gigabit NAS (predecessor to B800fs; DroboPro MB / MSP430F2132 + 2x LM95234).",
    ),
    "b800fs": LegacyDroboHardwareProfile(
        "b800fs", "Drobo B800fs", "Fugitoid", 8, "NAS", "Marvell Discovery Innovation MV78200 (1.2 GHz Dual ARM926EJ-S, 512 MiB DDR2)",
        "MSP430F2132", 1, "00C",
        pmu_uart_dev="/dev/ttyS1",
        notes=(
            "Live-verified 2026-12-26 (DroboPro MB V3.1, FW 2.1.8-7.38.78171): Dual-CPU AMP "
            "(CPU0 VxWorks 6.3 WIND 2.9 + CPU1 Linux 2.6.22.18), 64 MiB Spansion S29GL512P CFI NOR, "
            "2x 88SX7042 SATA, 88E1121R Dual-GbE, MSP430F2132 PMU v1.009.00192 [2] + 2x LM95234 "
            "(I2C 0x18/0x4E, 10 sensors), HStripe + DRStripe RDP only (zero PQStripe)."
        ),
    ),
    "b800i": LegacyDroboHardwareProfile(
        "b800i", "Drobo B800i", "Voltron", 8, "iSCSI", "Marvell Discovery Innovation MV78200 (1.2 GHz Dual ARM926EJ-S)",
        "MSP430F2132", 1, "00B",
        notes="8-bay iSCSI SAN (MV78200 + MSP430F2132 PMU).",
    ),
    "pro": LegacyDroboHardwareProfile(
        "pro", "DroboPro", "DroboPro", 8, "iSCSI", "Marvell Discovery Innovation MV78200 (1.2 GHz Dual ARM926EJ-S)",
        "MSP430F2132", 1, "008",
        notes="8-bay iSCSI / FireWire 800 / USB 2.0 (DroboPro MB V3.1 PCB + MSP430F2132 PMU).",
    ),
    "s": LegacyDroboHardwareProfile(
        "s", "Drobo S", "Kitt / Irona (Drobo3/4)", 5, "DAS", "Marvell Discovery MV78100 + Xilinx XC5VLX20T FPGA",
        "None", 1, "00A",
        notes="5-bay USB 3.0 / eSATA / FireWire 800 DAS.",
    ),
    "gen2": LegacyDroboHardwareProfile(
        "gen2", "Drobo Gen2 (4-Bay)", "Drobbie", 4, "DAS", "Marvell Orion 88F5182 + SedNet 1394",
        "None", 1, "002",
        notes="4-bay FireWire 800 / USB 2.0 DAS.",
    ),
    "droboshare": LegacyDroboHardwareProfile(
        "droboshare", "DroboShare", "Sled", 4, "Bridge", "Marvell Orion 88F5182-A2",
        "None", 1, "00F",
        notes="USB-to-Gigabit NAS bridge (Linux 2.6.12.6-arm1, sledd, Paragon ufsd.ko).",
    ),
    # --- Cavium Octeon MIPS64 Big-Endian ---
    "b1200i": LegacyDroboHardwareProfile(
        "b1200i", "Drobo B1200i", "Gort", 12, "iSCSI", "Cavium Octeon CN56xx MIPS64 BE",
        "None", 3, "010",
        notes="12-bay iSCSI SAN; sole Drobo with hardware GF(2^8) PQStripe4..10.",
    ),
    # --- Unreleased Models (Byte-Verified in DDService64d 3.6.1 & Shipped Armada XP vxWorks) ---
    "8n": LegacyDroboHardwareProfile(
        "8n", "Drobo 8N (Unreleased)", "Eve", 8, "NAS", "Armada XP / Next-Gen (no public .tdf)",
        "MSP430F2272", 2, "024", released=False,
        notes="ESADeviceType=21, PID 024, VxWorks BoardType=0x0A ('Eve', 'Directive?'), DroboSWAdapter NAS.",
    ),
    "b820n": LegacyDroboHardwareProfile(
        "b820n", "Drobo B820n (Unreleased)", "Krymax", 8, "NAS", "Armada XP / Next-Gen (no public .tdf)",
        "MSP430F2272", 2, "027", released=False,
        notes="ESADeviceType=22, PID 027, VxWorks BoardType=0x0B ('Krymax'), Business NAS.",
    ),
    "b820i": LegacyDroboHardwareProfile(
        "b820i", "Drobo B820i (Unreleased)", "B820i", 8, "iSCSI", "Unknown (no public .tdf)",
        "MSP430F2272", 1, "028", released=False,
        notes="ESADeviceType=23, PID 028, 3-port iSCSI SAN (base3port.png, GORTMGMT EMP).",
    ),
    "8i": LegacyDroboHardwareProfile(
        "8i", "Drobo 8i (Unreleased)", "WALL_E", 8, "iSCSI", "Armada XP / Next-Gen (no public .tdf)",
        "MSP430F2272", 1, "02D", released=False,
        notes="ESADeviceType=24, PID 02D, VxWorks BoardType=0x0C ('WALL_E'), 4-port iSCSI SAN (base4port.png).",
    ),
    "chase": LegacyDroboHardwareProfile(
        "chase", "Drobo Chase (Cancelled NAS)", "Chase", 5, "NAS", "Armada XP (presumed, no public .tdf)",
        "MSP430F2252", 2, "01B", released=False,
        notes="ESADevice::isChase() PID 01B, whitelisted in DroboSWAdapter NAS between 5N (01A) and B810i (01C).",
    ),
}


def get_profile(model_key: str) -> LegacyDroboHardwareProfile:
    raw_k = model_key.strip().lower().replace("-", "").replace(" ", "")
    if raw_k in LEGACY_DROBO_MODELS:
        return LEGACY_DROBO_MODELS[raw_k]
    k = raw_k.replace("drobo", "")
    if k in LEGACY_DROBO_MODELS:
        return LEGACY_DROBO_MODELS[k]
    raise KeyError(f"Unknown Drobo model '{model_key}'. Valid models: {', '.join(sorted(LEGACY_DROBO_MODELS))}")


def make_authentic_serial(profile: LegacyDroboHardwareProfile, suffix: str = "00001") -> str:
    """Build a 15-char Drobo serial with exact DDService 3-hex-digit product code at [7:10]."""
    clean_suffix = "".join(ch for ch in suffix if ch.isalnum())[:5].rjust(5, "0")
    return f"DRB2601{profile.ddservice_hex_id}{clean_suffix}"
