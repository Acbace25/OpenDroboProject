# Drobo 5N / 5N2 / 5D MSP430F2252 PMU Firmware (`firmware/pmu/`)

Flash firmware images for the **TI `MSP430F2252`** (38-pin TSSOP) Power Management Unit (PMU) microcontroller (communicating with the Armada XP SoC over UART2 at 38400 8N1). Confirmed **`100.000%` byte-identical** unified build across **Drobo 5N (`4.2.1`), Drobo 5N2 (`Baymax`), Drobo 5D (`4.2.3`), and Drobo 5D3**.

> 🛡️ **OpenDrobo "Immortal PMU" Firmware (Customizable 4-Layer Brownout-Proof Build + No-Solder `.tdf` Proof):**
> See [**`immortal-pmu.md`**](immortal-pmu.md) and [`tools/msp430-pmu/build_immortal_pmu.py`](../../../../tools/msp430-pmu/build_immortal_pmu.py)!

## Archived Stock Images

| File | Format | MSP430 Segments / Role |
|---|---|---|
| [`PMU_Full_v307a.txt`](PMU_Full_v307a.txt) | TI-TXT (UniFlash) | **Combined full flash image (`v307A`)** — recommended stock baseline for TI `MSP-FET430UIF` / UniFlash reflashing |
| [`PMU_Full_v307a.srec`](PMU_Full_v307a.srec) | Motorola S-Record | Combined full flash image (`v307A`) |
| [`App_v122.txt`](App_v122.txt) / [`App_v122.srec`](App_v122.srec) | TI-TXT / S-Record | Main PMU application firmware (`@1000` + `@C000`) |
| [`Failsafe_v3.txt`](Failsafe_v3.txt) / [`Failsafe_v3.srec`](Failsafe_v3.srec) | TI-TXT / S-Record | Failsafe bootloader & interrupt vectors (`@1080` + `@E800` + `@FFE0`) |

## Usage & Protocol Reference

- [**OpenDrobo "Immortal PMU" Guide & 4-Layer Options (`immortal-pmu.md`)**](immortal-pmu.md) 🛡️ — Zero-flash-write `App`, nuclear-proof `Failsafe`, `stay-off`/`auto` power-on choice, and no-solder `.tdf` auto-upgrade proof.
- [**Drobo 5N2 / 5N / 5D Hardware Recovery Hubs**](../../../drobo-5n2/hardware-recovery/README.md) — Exact 1×4 Spy-Bi-Wire pinout, Blue Isolation Jumper, `MSP-FET430UIF` wiring, and 3-for-3 forensic proof.
- [**PMU Failure & MSP430 Reflash Guide**](../../pmu-recovery.md) · [**MSP430 PMU UART Protocol**](../../pmu-msp430-protocol.md)
