#!/usr/bin/env python3
"""OpenDrobo Solderless Mainline Debian 13 Kit — ENVY.bin & 5N/5N2 DTB Generator.

Generates a byte-exact `ENVY.bin` file parsed automatically by stock Drobo 5N/5N2 U-Boot
(`UBSW.bin` `vxEnvUpdateFile` parser @ `0x00622E94`: `usb start; fatload usb 0 2000000 ENVY.bin`)
so you can configure mainline Debian 13 (`georgestephanis/drobo-5n`) WITHOUT soldering UART
wires to `J2` or manually pasting 35 U-Boot lines over a 16-byte RX FIFO!

Enhancements over manual U-Boot setup:
  1. 100% solderless `ENVY.bin` (`set NAME VALUE` lines, auto-saved to SPI flash by U-Boot).
  2. Early `pmu K` (`pmuCpuAwake`) right inside `dbsel` so the power button never hard-cuts
     power during early boot before systemd starts `drobo-powerbtn` / `opendrobo-legacy`.
  3. Optional `--msata-boot` (~79s boot from mSATA `ide 1:2` with eUSB fallback) &
     `--rescue-button` (`GPIO 65` pinhole rescue boot from eUSB stick).
  4. Optional `--restore-stock` mode to generate a 1-file `ENVY.bin` reverting straight back
     to stock Drobo OS (`amp_enable=yes`, `bootcmd=amp_boot`).
  5. Optional Drobo 5N2 (`Baymax 1.0`) Dual-GbE `drobo5n2-fixups.dtsi` generation (`eth0` PHY 0
     + `eth1` PHY 1 with user MAC addresses).

SAFETY REMINDER: Before replacing Drobo OS on any Drobo 5N/5N2, flash OpenDrobo Immortal PMU
(`App_Immortal_v124`) via Drobo Dashboard FIRST so your TI MSP430F2252 can NEVER brownout-brick
(`0xF32C = 0x0000`) under Debian 13 when the 10-year-old 18650 battery ages out!

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

MAC_RE = re.compile(r"^([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$")


def _quote_envy_val(val: str) -> str:
    """Format a value for UBSW.bin's ENVY.bin `set NAME VALUE` parser (`0x622E94`)."""
    if any(ch in val for ch in (" ", "\t", ";", "$", "|")):
        return f"'{val}'"
    return val


def build_debian_envy_lines(
    *,
    model: str = "5n",
    bootdelay: int = 3,
    early_pmu_awake: bool = True,
    msata_boot: bool = False,
    rescue_button: bool = False,
    restore_stock: bool = False,
) -> list[str]:
    """Return the ordered list of `set NAME VALUE` lines for U-Boot `ENVY.bin`."""
    model_norm = model.strip().lower()
    if model_norm not in ("5n", "5n2"):
        raise ValueError(f"Unsupported model '{model}'. Expected '5n' or '5n2'.")

    if restore_stock:
        return [
            "set bootdelay 0",
            "set amp_enable yes",
            "set autostart yes",
            "set bootcmd amp_boot",
        ]

    # Core George Stephanis Debian 13 boot + trial/prev fallback chain, enhanced with early `pmu K`
    pairs: list[tuple[str, str]] = [
        ("bootdelay", str(max(0, min(30, int(bootdelay))))),
        ("bootcmd_stock", "amp_boot"),
        ("amp_enable", "no"),
        ("autostart", "no"),
        ("dbusb", "usb start"),
        ("dbstop", "usb stop"),
        ("dbgo", "go 8000000"),
        # Power LED yellow (GPIO 28=Red, GPIO 35=Green) + optional early `pmu K` so power button is safe at boot!
        ("dbled", "gpio s 28; gpio s 35; pmu K" if early_pmu_awake else "gpio s 28; gpio s 35"),
        ("dbdtb", "ext2load usb 0:1 3f00000 /boot/drobo/drobo5n.dtb"),
        ("dbini", "ext2load usb 0:1 4000000 /boot/drobo/initrd"),
        ("dbk0", "ext2load usb 0:1 b000000 /boot/drobo/kernel.0"),
        ("dbk1", "ext2load usb 0:1 b800000 /boot/drobo/kernel.1"),
        ("dbk2", "ext2load usb 0:1 c000000 /boot/drobo/kernel.2"),
        ("dbk3", "ext2load usb 0:1 c800000 /boot/drobo/kernel.3"),
        ("dbk4", "ext2load usb 0:1 d000000 /boot/drobo/kernel.4"),
        ("dbu0", "bootm b000000"),
        ("dbu1", "bootm b800000"),
        ("dbu2", "bootm c000000"),
        ("dbu3", "bootm c800000"),
        ("dbu4", "bootm d000000"),
        ("dbpdtb", "ext2load usb 0:1 3f00000 /boot/drobo/prev/drobo5n.dtb"),
        ("dbpini", "ext2load usb 0:1 4000000 /boot/drobo/prev/initrd"),
        ("dbpk0", "ext2load usb 0:1 b000000 /boot/drobo/prev/kernel.0"),
        ("dbpk1", "ext2load usb 0:1 b800000 /boot/drobo/prev/kernel.1"),
        ("dbpk2", "ext2load usb 0:1 c000000 /boot/drobo/prev/kernel.2"),
        ("dbpk3", "ext2load usb 0:1 c800000 /boot/drobo/prev/kernel.3"),
        ("dbpk4", "ext2load usb 0:1 d000000 /boot/drobo/prev/kernel.4"),
        ("dbcur", "run dbdtb dbini dbk0 dbk1 dbk2 dbk3 dbk4 dbu0 dbu1 dbu2 dbu3 dbu4"),
        ("dbprv", "echo DROBO: booting prev; run dbpdtb dbpini dbpk0 dbpk1 dbpk2 dbpk3 dbpk4 dbu0 dbu1 dbu2 dbu3 dbu4"),
        ("dbboot", "run dbstop dbgo"),
        ("dbnorm", "run dbcur dbboot || run dbprv dbboot"),
        (
            "dbtrial",
            'if test "x$dbtry" = "x$dbtrialid"; then echo DROBO: trial $dbtrialid failed; run dbprv dbboot; '
            "else echo DROBO: trial boot $dbtrialid; setenv dbtry $dbtrialid; saveenv; run dbcur dbboot || run dbprv dbboot; fi",
        ),
    ]

    if msata_boot:
        # Power on mSATA (GPIO 66: bank 2 reg 0xd0018180=5, 0xd0018184=2), probe ide 1:2 (ext2 drobo-boot!)
        pairs.extend([
            ("dbmsata", "mw.l d0018180 5; mw.l d0018184 2; ide reset"),
            ("dbpick", "setenv dbdev 'usb 0:1'; run dbmsata; if ext2load ide 1:2 1000000 /boot/drobo/VERSION; then echo DROBO: boot files from the SSD; setenv dbdev 'ide 1:2'; fi"),
            ("dbdtb", "ext2load $dbdev 3f00000 /boot/drobo/drobo5n.dtb"),
            ("dbini", "ext2load $dbdev 4000000 /boot/drobo/initrd"),
            ("dbk0", "ext2load $dbdev b000000 /boot/drobo/kernel.0"),
            ("dbk1", "ext2load $dbdev b800000 /boot/drobo/kernel.1"),
            ("dbk2", "ext2load $dbdev c000000 /boot/drobo/kernel.2"),
            ("dbk3", "ext2load $dbdev c800000 /boot/drobo/kernel.3"),
            ("dbk4", "ext2load $dbdev d000000 /boot/drobo/kernel.4"),
            ("dbpdtb", "ext2load $dbdev 3f00000 /boot/drobo/prev/drobo5n.dtb"),
            ("dbpini", "ext2load $dbdev 4000000 /boot/drobo/prev/initrd"),
            ("dbpk0", "ext2load $dbdev b000000 /boot/drobo/prev/kernel.0"),
            ("dbpk1", "ext2load $dbdev b800000 /boot/drobo/prev/kernel.1"),
            ("dbpk2", "ext2load $dbdev c000000 /boot/drobo/prev/kernel.2"),
            ("dbpk3", "ext2load $dbdev c800000 /boot/drobo/prev/kernel.3"),
            ("dbpk4", "ext2load $dbdev d000000 /boot/drobo/prev/kernel.4"),
        ])

    if rescue_button:
        # SoC GPIO 65 pinhole button (active-LOW at 0xd0018190 bit 1): boots /boot/drobo/rescue from eUSB stick
        pairs.extend([
            ("dbrdtb", "ext2load usb 0:1 3f00000 /boot/drobo/rescue/drobo5n.dtb"),
            ("dbrini", "ext2load usb 0:1 4000000 /boot/drobo/rescue/initrd"),
            ("dbrk0", "ext2load usb 0:1 b000000 /boot/drobo/rescue/kernel.0"),
            ("dbrk1", "ext2load usb 0:1 b800000 /boot/drobo/rescue/kernel.1"),
            ("dbrk2", "ext2load usb 0:1 c000000 /boot/drobo/rescue/kernel.2"),
            ("dbrk3", "ext2load usb 0:1 c800000 /boot/drobo/rescue/kernel.3"),
            ("dbrk4", "ext2load usb 0:1 d000000 /boot/drobo/rescue/kernel.4"),
            ("dbresc", "echo DROBO: booting rescue from eUSB; gpio s 28; gpio c 35; run dbrdtb dbrini dbrk0 dbrk1 dbrk2 dbrk3 dbrk4 dbu0 dbu1 dbu2 dbu3 dbu4 dbboot"),
            ("dbbtn", "itest.l *d0018190 == 0 || itest.l *d0018190 == 1 || itest.l *d0018190 == 4 || itest.l *d0018190 == 5"),
        ])

    # Assemble final dbsel & bootcmd
    sel_parts = ["run dbled", "setenv dbtrialid", "run dbusb"]
    if rescue_button:
        sel_parts.append("if run dbbtn; then run dbresc; fi")
    if msata_boot:
        sel_parts.append("run dbpick")
        trial_load = "if ext2load $dbdev 1000000 /boot/drobo/trial; then source 1000000; run dbtrial; else run dbnorm; fi"
    else:
        trial_load = "if ext2load usb 0:1 1000000 /boot/drobo/trial; then source 1000000; run dbtrial; else run dbnorm; fi"
    sel_parts.append(trial_load)

    pairs.append(("dbsel", "; ".join(sel_parts)))
    pairs.append(("bootcmd", "run dbsel"))
    return [f"set {k} {_quote_envy_val(v)}" for k, v in pairs]


def render_5n2_fixups_dtsi(eth0_mac: str | None = None, eth1_mac: str | None = None) -> str:
    """Generate a Drobo 5N2 (`Baymax 1.0`) Dual-GbE Device Tree overlay extending `drobo5n-base.dts`."""
    for label, mac in (("eth0", eth0_mac), ("eth1", eth1_mac)):
        if mac is not None and not MAC_RE.match(mac):
            raise ValueError(f"Invalid {label} MAC address '{mac}' (expected aa:bb:cc:dd:ee:ff)")

    eth0_line = f'\tlocal-mac-address = [{eth0_mac.lower().replace(":", " ")}];\n' if eth0_mac else ""
    eth1_line = f'\tlocal-mac-address = [{eth1_mac.lower().replace(":", " ")}];\n' if eth1_mac else ""

    return f"""/*
 * OpenDrobo Drobo 5N2 ("Baymax 1.0", MV78460 Rev2 1.6 GHz Dual-GbE) Device Tree Fixups.
 * Drop-in replacement for `drobo5n-fixups.dtsi` on Drobo 5N2 hardware!
 *
 * Verified live on Acbace25's Drobo 5N2 (`ethtool eth1` -> `PHYAD: 1`, 1000Mb/s Full):
 *   - eth0 = ethernet@70000 (MDIO PHY 0, rgmii-id, bm,pool-long = 0)
 *   - eth1 = ethernet@74000 (MDIO PHY 1, rgmii-id, bm,pool-long = 1)
 * Only the unwired SGMII ports (`ethernet@30000` & `ethernet@34000`) and PHYs 2/3 are disabled.
 */

&{{/}} {{
\tmodel = "Drobo 5N2 (Baymax 1.0)";
}};

/* Enable BOTH wired Gigabit ports on Drobo 5N2 (eth0 @ 0x70000 PHY 0, eth1 @ 0x74000 PHY 1). */
&{{/soc/internal-regs/ethernet@70000}} {{
\tstatus = "okay";
{eth0_line}}};

&{{/soc/internal-regs/ethernet@74000}} {{
\tstatus = "okay";
{eth1_line}}};

/* Disable only the two unwired SGMII Ethernet ports & unused PHYs on the reference DB-78460-BP tree. */
&{{/soc/internal-regs/ethernet@30000}} {{ status = "disabled"; /delete-property/ phy; }};
&{{/soc/internal-regs/ethernet@34000}} {{ status = "disabled"; /delete-property/ phy; }};
/delete-node/ &{{/soc/internal-regs/mdio@72004/ethernet-phy@2}};
/delete-node/ &{{/soc/internal-regs/mdio@72004/ethernet-phy@3}};

/* mSATA power is SoC GPIO 66 (bank 2, line 2), active high. Keep it on: the slot isn't hot-swap. */
&{{/soc/internal-regs/gpio@18180}} {{
\tmsata-power-hog {{
\t\tgpio-hog;
\t\tgpios = <2 0>;
\t\toutput-high;
\t\tline-name = "msata-power";
\t}};
}};

/* Same 5-slot backplane PCA9555 expanders (`U13` @ 0x20 LEDs, `U15` @ 0x23 power/detect) as Drobo 5N. */
&{{/soc/internal-regs/i2c@11100}} {{
\t#address-cells = <1>;
\t#size-cells = <0>;

\tbay_leds: gpio@20 {{
\t\tcompatible = "nxp,pca9555";
\t\treg = <0x20>;
\t\tgpio-controller;
\t\t#gpio-cells = <2>;
\t\tgpio-line-names =
\t\t\t"bay3-led-a", "bay3-led-b", "bay2-led-a", "bay2-led-b",
\t\t\t"bay1-led-a", "bay1-led-b", "bay0-led-a", "bay0-led-b",
\t\t\t"bay4-led-a", "bay4-led-b", "", "", "", "", "", "";
\t}};

\tbay_power: gpio@23 {{
\t\tcompatible = "nxp,pca9555";
\t\treg = <0x23>;
\t\tgpio-controller;
\t\t#gpio-cells = <2>;
\t\tgpio-line-names =
\t\t\t"bay3-power", "bay2-power", "bay1-power", "bay0-power",
\t\t\t"bay4-power", "", "", "",
\t\t\t"bay3-detect", "bay2-detect", "bay1-detect", "bay0-detect",
\t\t\t"bay4-detect", "", "", "";
\t}};
}};
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate solderless ENVY.bin U-Boot config (and optional 5N2 dual-GbE DTB fixups) for mainline Debian 13."
    )
    parser.add_argument("--model", choices=("5n", "5n2"), default="5n", help="Target Drobo model (default: 5n)")
    parser.add_argument("--out", type=Path, default=Path("ENVY.bin"), help="Output path for ENVY.bin (default: ./ENVY.bin)")
    parser.add_argument("--bootdelay", type=int, default=3, help="U-Boot bootdelay in seconds (default: 3)")
    parser.add_argument("--no-early-pmu-k", action="store_true", help="Omit early `pmu K` in U-Boot dbsel")
    parser.add_argument("--msata-boot", action="store_true", help="Enable fast mSATA SSD (`ide 1:2` ext2) boot with eUSB fallback")
    parser.add_argument("--rescue-button", action="store_true", help="Enable GPIO 65 pinhole rescue boot from eUSB stick")
    parser.add_argument("--restore-stock", action="store_true", help="Generate ENVY.bin that reverts U-Boot back to stock Drobo OS (`amp_boot`)")
    parser.add_argument("--dtsi-out", type=Path, default=None, help="Optional output path for Drobo 5N2 dual-GbE fixups .dtsi")
    parser.add_argument("--eth0-mac", default=None, help="Optional eth0 MAC address (aa:bb:cc:dd:ee:ff) for 5N2 .dtsi")
    parser.add_argument("--eth1-mac", default=None, help="Optional eth1 MAC address (aa:bb:cc:dd:ee:ff) for 5N2 .dtsi")
    args = parser.parse_args(argv)

    lines = build_debian_envy_lines(
        model=args.model,
        bootdelay=args.bootdelay,
        early_pmu_awake=not args.no_early_pmu_k,
        msata_boot=args.msata_boot,
        rescue_button=args.rescue_button,
        restore_stock=args.restore_stock,
    )
    # Use strict Unix LF line endings (required by UBSW.bin's ENVY.bin parser @ 0x622E94)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(("\n".join(lines) + "\n").encode("ascii"))
    print(f"[OK] Wrote {args.out} ({len(lines)} U-Boot `set` commands, LF-only, model={args.model.upper()})")

    if not args.restore_stock:
        print(
            "[SAFETY] IMPORTANT: Before wiping Drobo OS, flash OpenDrobo Immortal PMU (v124) via Drobo Dashboard FIRST!\n"
            "         Stock MSP430 App_v122 bricks 0xF32C=0x0000 on power loss when the 18650 battery ages out."
        )

    if args.dtsi_out is not None:
        dtsi_text = render_5n2_fixups_dtsi(eth0_mac=args.eth0_mac, eth1_mac=args.eth1_mac)
        args.dtsi_out.parent.mkdir(parents=True, exist_ok=True)
        args.dtsi_out.write_bytes(dtsi_text.encode("utf-8"))
        print(f"[OK] Wrote Drobo 5N2 Dual-GbE DTB overlay: {args.dtsi_out}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
