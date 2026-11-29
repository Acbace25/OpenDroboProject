# Drobo 5N MSP430 PMU Firmware (`firmware/pmu/`)

Flash firmware images for the Drobo 5N's **TI MSP430F1611IPM** Power Management Unit (PMU) microcontroller (communicating with the Armada XP SoC over UART2 at 38400 8N1). Confirmed identical unified build used on both **Drobo 5N** and **Drobo 5D3**.

## Archived Images

| File | Format | MSP430 Segments / Role |
|---|---|---|
| [`PMU_Full_v307a.txt`](PMU_Full_v307a.txt) | TI-TXT (UniFlash) | **Combined full flash image (`v307A`)** — recommended for TI LaunchPad reflashing |
| [`PMU_Full_v307a.srec`](PMU_Full_v307a.srec) | Motorola S-Record | Combined full flash image (`v307A`) |
| [`App_v122.txt`](App_v122.txt) / [`App_v122.srec`](App_v122.srec) | TI-TXT / S-Record | Main PMU application firmware (`@1000` + `@C000`) |
| [`Failsafe_v3.txt`](Failsafe_v3.txt) / [`Failsafe_v3.srec`](Failsafe_v3.srec) | TI-TXT / S-Record | Failsafe bootloader & interrupt vectors (`@1080` + `@E800` + `@FFE0`) |

## Usage & Protocol Reference

- See [**PMU Failure & MSP430 Reflash Guide**](../../pmu-recovery.md) for diagnosing PMU boot loops (`pmuCmd: "V" --> ""`) and reflashing with a TI LaunchPad.
- See [**MSP430 PMU UART Protocol**](../../pmu-msp430-protocol.md) for the UART2 command set.
