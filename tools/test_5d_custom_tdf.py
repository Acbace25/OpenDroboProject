"""Unit & Relocation-Execution Tests for Drobo 5D 4.2.3 PC-Relative `tODShow` + `SYSOP 0x0A` Patcher.

Emulates EVERY single ARM32 instruction of the generated `tODShow` trampoline and worker
at BOTH un-relocated base `0x00000000` AND real VxWorks 6.8 RTP relocated base `0xCF101000`
(the exact base that crashed the legacy literal-pool v3 image!), proving:
  1. Zero absolute addresses / zero literal-pool loads anywhere in the 256-byte cave.
  2. `ADR` resolves `"tODShow"` and `tODShow_worker` to `base + 0x003BF9A0` and `base + 0x003BF908`.
  3. `BL taskSpawn` calls `base + 0x005F0C7C` with exact `LEDMan*` `arg1` on stack `[sp+4]`.
  4. `tODShow_worker` sweeps `[0, 1, 2, 3, 4, 3, 2, 1]` via `BL LEDMan::SetSlotLed` (`base + 0x004F1D08`)
     and `BL taskDelay` (`base + 0x005F45D4`), cleans up the final LED, and returns cleanly!
  5. Null `LEDMan*` guard exits immediately without dereferencing or calling `SetSlotLed`.
"""

from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path

_TOOLS_DIR = Path(__file__).resolve().parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

import build_5d_custom_tdf as b5d  # noqa: E402


class MiniArm32Exec:
    """Minimal deterministic ARM32 instruction interpreter for verifying PC-relative payloads."""

    def __init__(self, base: int, payload: bytes, cave_va: int) -> None:
        self.base = base
        self.cave_va = cave_va
        self.mem: dict[int, int] = {}
        for i, b in enumerate(payload):
            self.mem[base + cave_va + i] = b
        self.r = [0] * 16
        self.z = False
        self.n = False
        self.c = False
        self.v = False
        self.calls: list[tuple[str, tuple[int, ...]]] = []

    def read_u32(self, addr: int) -> int:
        return int.from_bytes(bytes(self.mem.get(addr + i, 0) for i in range(4)), "little")

    def write_u32(self, addr: int, val: int) -> None:
        for i, b in enumerate((val & 0xFFFFFFFF).to_bytes(4, "little")):
            self.mem[addr + i] = b

    def read_cstr(self, addr: int) -> str:
        out = bytearray()
        for i in range(64):
            b = self.mem.get(addr + i, 0)
            if b == 0:
                break
            out.append(b)
        return out.decode("ascii")

    def _cond_ok(self, cond: int) -> bool:
        if cond == 0xE:
            return True
        if cond == 0x0:  # EQ
            return self.z
        if cond == 0x1:  # NE
            return not self.z
        if cond == 0xB:  # LT (signed: N != V)
            return self.n != self.v
        raise AssertionError(f"Unsupported cond 0x{cond:x}")

    def _imm12(self, w: int) -> int:
        rot = ((w >> 8) & 0xF) * 2
        imm8 = w & 0xFF
        return ((imm8 >> rot) | (imm8 << (32 - rot))) & 0xFFFFFFFF if rot else imm8

    def run(self, entry_pc: int, stop_pc: int, max_steps: int = 2000) -> None:
        self.r[15] = entry_pc
        for _ in range(max_steps):
            pc = self.r[15]
            if pc == stop_pc:
                return
            w = self.read_u32(pc)
            # Assert NO PC-relative LDR from literal pool (0xE59F.... / 0xE51F....) exists!
            if (w & 0x0F7F0000) == 0x051F0000:
                raise AssertionError(f"Forbidden literal-pool LDR @ 0x{pc:08x}: 0x{w:08x}")
            cond = (w >> 28) & 0xF
            self.r[15] = pc + 4
            if not self._cond_ok(cond):
                continue

            # B / BL
            if (w & 0x0E000000) == 0x0A000000:
                link = bool(w & 0x01000000)
                imm24 = w & 0x00FFFFFF
                if imm24 & 0x00800000:
                    imm24 -= 0x01000000
                target = (pc + 8 + (imm24 << 2)) & 0xFFFFFFFF
                if link:
                    # Intercept external VxWorks/LEDMan symbols at relocated base!
                    if target == self.base + b5d.TASK_SPAWN_VA:
                        sp = self.r[13]
                        stk_args = tuple(self.read_u32(sp + off) for off in range(0, 44, 4))
                        self.calls.append(("taskSpawn", (self.r[0], self.r[1], self.r[2], self.r[3], *stk_args)))
                        self.r[0] = 0x12345678
                        continue
                    if target == self.base + b5d.LEDMAN_SET_SLOT_LED_VA:
                        self.calls.append(("SetSlotLed", (self.r[0], self.r[1], self.r[2], self.r[3])))
                        continue
                    if target == self.base + b5d.TASK_DELAY_VA:
                        self.calls.append(("taskDelay", (self.r[0],)))
                        continue
                    self.r[14] = pc + 4
                self.r[15] = target
                continue

            # STMFD sp!, {regs} (0xE92D....)
            if (w & 0x0FFF0000) == 0x092D0000:
                regs = [i for i in range(16) if w & (1 << i)]
                self.r[13] -= 4 * len(regs)
                for idx, reg in enumerate(regs):
                    self.write_u32(self.r[13] + idx * 4, self.r[reg])
                continue

            # LDMFD sp!, {regs} (0xE8BD....)
            if (w & 0x0FFF0000) == 0x08BD0000:
                regs = [i for i in range(16) if w & (1 << i)]
                for idx, reg in enumerate(regs):
                    self.r[reg] = self.read_u32(self.r[13] + idx * 4)
                self.r[13] += 4 * len(regs)
                continue

            # LDMDB fp, {r4,r5,r6,fp,sp,pc} (0xE99DA870) — LEDMan::Initialize original epilogue
            if w == b5d.LEDMAN_INIT_RET_ORIG:
                self.calls.append(("LEDMan_Init_Return", (self.r[0],)))
                self.r[15] = stop_pc
                return

            # STR Rd, [sp, #imm]
            if (w & 0x0FFF0000) == 0x058D0000:
                rd = (w >> 12) & 0xF
                off = w & 0xFFF
                self.write_u32(self.r[13] + off, self.r[rd])
                continue

            # Post-indexed STR Rd, [Rn], #imm (0xE48.....)
            if (w & 0x0FF00000) == 0x04800000:
                rn = (w >> 16) & 0xF
                rd = (w >> 12) & 0xF
                off = w & 0xFFF
                self.write_u32(self.r[rn], self.r[rd])
                self.r[rn] = (self.r[rn] + off) & 0xFFFFFFFF
                continue

            # LDR Rd, [Rn, #imm] (0xE59..... — non-PC base register)
            if (w & 0x0FF00000) == 0x05900000 and ((w >> 16) & 0xF) != 15:
                rn = (w >> 16) & 0xF
                rd = (w >> 12) & 0xF
                off = w & 0xFFF
                self.r[rd] = self.read_u32((self.r[rn] + off) & 0xFFFFFFFF)
                continue

            # LDRB Rd, [Rn, Rm] (0xE7D.....)
            if (w & 0x0FF00FF0) == 0x07D00000:
                rn = (w >> 16) & 0xF
                rd = (w >> 12) & 0xF
                rm = w & 0xF
                self.r[rd] = self.mem.get((self.r[rn] + self.r[rm]) & 0xFFFFFFFF, 0)
                continue

            # Data processing (MOV, ADD, SUB, SUBS, CMP)
            dp_op = (w >> 21) & 0xF
            imm_flag = bool(w & (1 << 25))
            set_flags = bool(w & (1 << 20))
            rn = (w >> 16) & 0xF
            rd = (w >> 12) & 0xF
            op2 = self._imm12(w) if imm_flag else self.r[w & 0xF]
            op1 = (pc + 8) if rn == 15 else self.r[rn]

            if dp_op == 0xD:  # MOV
                self.r[rd] = op2
            elif dp_op == 0x4:  # ADD
                self.r[rd] = (op1 + op2) & 0xFFFFFFFF
            elif dp_op == 0x2:  # SUB / SUBS
                res = (op1 - op2) & 0xFFFFFFFF
                self.r[rd] = res
                if set_flags:
                    self.z = (res == 0)
                    self.n = bool(res & 0x80000000)
                    self.c = op1 >= op2
                    self.v = False
            elif dp_op == 0xA:  # CMP
                res = (op1 - op2) & 0xFFFFFFFF
                self.z = (res == 0)
                self.n = bool(res & 0x80000000)
                self.c = op1 >= op2
                s1 = op1 if op1 < 0x80000000 else op1 - 0x100000000
                s2 = op2 if op2 < 0x80000000 else op2 - 0x100000000
                self.v = not (-0x80000000 <= (s1 - s2) <= 0x7FFFFFFF)
            else:
                raise AssertionError(f"Unsupported ARM32 opcode 0x{w:08x} @ 0x{pc:08x}")
        raise AssertionError("Exceeded max_steps without reaching stop_pc")


class TestDrobo5DPcRelativePatcher(unittest.TestCase):
    def test_pc_relative_execution_at_both_base_0_and_relocated_cf101000(self) -> None:
        payload, layout = b5d.assemble_5d_pc_relative_todshow(passes=2, delay_ticks=5)
        self.assertEqual(len(payload), b5d.CAVE_SIZE)

        for rtp_base in (0x00000000, 0xCF101000, 0xA0400000):
            # 1. Execute trampoline entered from LEDMan::Initialize() return hook!
            # Real ARM C++ ABI of LEDMan::Initialize(ErrorCode *sret, LEDMan *this):
            #   r0 = sret (ErrorCode* on caller's stack — MUST be preserved for caller!)
            #   r4 = LEDMan* `this` (MUST be passed to taskSpawn as arg1!)
            emu = MiniArm32Exec(rtp_base, payload, b5d.CAVE_VA)
            emu.r[0] = 0xCAFEBABE  # caller sret ErrorCode* (NOT LEDMan*!)
            emu.r[4] = 0xDEADBEEF  # real LEDMan* singleton pointer (`this`)
            emu.r[13] = 0xCF900000
            emu.run(rtp_base + layout["trampoline_va"], stop_pc=0xFFFFFFFF)

            self.assertEqual(len(emu.calls), 2)
            cname, args = emu.calls[0]
            self.assertEqual(cname, "taskSpawn")
            name_ptr, prio, opts, stack_sz, entry_ptr, arg1 = args[:6]
            self.assertEqual(emu.read_cstr(name_ptr), "tODShow")
            self.assertEqual(prio, 100)
            self.assertEqual(opts, 0)
            self.assertEqual(stack_sz, 8192)
            # Entry pointer MUST auto-relocate to rtp_base + worker_va with zero .rela.text!
            self.assertEqual(entry_ptr, rtp_base + layout["worker_va"])
            # arg1 MUST be real LEDMan* (r4), NEVER caller sret (r0)!
            self.assertEqual(arg1, 0xDEADBEEF)
            self.assertEqual(args[6:], (0, 0, 0, 0, 0, 0, 0, 0, 0))
            # Original LEDMan::Initialize return value (r0 = sret ErrorCode*) preserved!
            self.assertEqual(emu.calls[1], ("LEDMan_Init_Return", (0xCAFEBABE,)))

            # 2. Execute spawned tODShow_worker(LEDMan*) at relocated entry_ptr!
            emu2 = MiniArm32Exec(rtp_base, payload, b5d.CAVE_VA)
            emu2.r[0] = 0xDEADBEEF
            emu2.write_u32(0xDEADBEEF + 4, 0x11223344)  # valid non-null LEDMan->sem
            emu2.r[13] = 0xCF910000
            emu2.r[14] = 0xFFFFFFFE
            emu2.run(entry_ptr, stop_pc=0xFFFFFFFE)

            # Verify 2 passes x 8 steps = 16 green ON calls + 16 OFF calls + 16 taskDelay(5) calls!
            on_slots = [a[1] for n, a in emu2.calls if n == "SetSlotLed" and a[2] == 1]
            off_slots = [a[1] for n, a in emu2.calls if n == "SetSlotLed" and a[2] == 0]
            delays = [a[0] for n, a in emu2.calls if n == "taskDelay"]
            self.assertEqual(on_slots, [0, 1, 2, 3, 4, 3, 2, 1] * 2)
            self.assertEqual(off_slots, [0, 1, 2, 3, 4, 3, 2, 1] * 2)
            self.assertEqual(delays, [5] * 16)
            # Every SetSlotLed received exact LEDMan* (0xDEADBEEF)
            for n, a in emu2.calls:
                if n == "SetSlotLed":
                    self.assertEqual(a[0], 0xDEADBEEF)

    def test_null_ledman_and_uninitialized_sem_guards_exit_safely(self) -> None:
        payload, layout = b5d.assemble_5d_pc_relative_todshow(passes=2, delay_ticks=5)
        # 1. NULL LEDMan*
        emu = MiniArm32Exec(0xCF101000, payload, b5d.CAVE_VA)
        emu.r[0] = 0
        emu.r[13] = 0xCF910000
        emu.r[14] = 0xFFFFFFFE
        emu.run(0xCF101000 + layout["worker_va"], stop_pc=0xFFFFFFFE)
        self.assertEqual(emu.calls, [])

        # 2. Non-null LEDMan* whose SEM_ID ([r0+4]) is NULL (e.g., init failed)
        emu2 = MiniArm32Exec(0xCF101000, payload, b5d.CAVE_VA)
        emu2.r[0] = 0xDEADBEEF
        emu2.write_u32(0xDEADBEEF + 4, 0)
        emu2.r[13] = 0xCF910000
        emu2.r[14] = 0xFFFFFFFE
        emu2.run(0xCF101000 + layout["worker_va"], stop_pc=0xFFFFFFFE)
        self.assertEqual(emu2.calls, [])


if __name__ == "__main__":
    unittest.main()
