"""Randomized differential test of the CPU against an independent oracle.

The oracle below is a deliberately separate, table-free statement of the RV32I
semantics written with plain Python integers (floor division and modulo
instead of masks and shifts where possible). Random single instructions are
run on both with random register state, including aliased registers and x0
destinations, and the resulting registers, pc and memory must agree.
"""

import random
from typing import List, Optional, Tuple

import pytest

import rvenc
from rv32.cpu import CPU, InstructionAddressMisaligned, MisalignedAccess
from rv32.memory import Memory

MOD = 1 << 32
DATA_BASE = 0x2000
DATA_SIZE = 64
CODE_PC = 0x100
SEEDS = range(8)
CASES_PER_SEED = 250

INTERESTING = [0, 1, 2, 31, 32, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF, 0xFFFFFFFE, 0x0000FFFF, 0x80008000]


def s32(x: int) -> int:
    x %= MOD
    return x - MOD if x >= MOD // 2 else x


def sext(value: int, bits: int) -> int:
    value %= 1 << bits
    return value - (1 << bits) if value >= 1 << (bits - 1) else value


class Oracle:
    """Executes one instruction on copies of the state."""

    def __init__(self, regs: List[int], pc: int, data: bytearray) -> None:
        self.regs = list(regs)
        self.pc = pc
        self.data = bytearray(data)

    def set(self, rd: int, value: int) -> None:
        if rd:
            self.regs[rd] = value % MOD

    def run(self, kind: str, name: str, rd: int, rs1: int, rs2: int, imm: int) -> Optional[str]:
        a, b = self.regs[rs1], self.regs[rs2]
        next_pc = (self.pc + 4) % MOD
        if kind == "r":
            sh = b % 32
            value = {
                "add": a + b, "sub": a - b, "sll": a * 2 ** sh, "srl": a // 2 ** sh,
                "sra": s32(a) // 2 ** sh, "slt": int(s32(a) < s32(b)), "sltu": int(a < b),
                "xor": a ^ b, "or": a | b, "and": a & b,
            }[name]
            self.set(rd, value)
        elif kind == "i":
            c = imm % MOD  # sign-extended immediate as an unsigned word
            value = {
                "addi": a + c, "slti": int(s32(a) < imm), "sltiu": int(a < c),
                "xori": a ^ c, "ori": a | c, "andi": a & c,
            }[name]
            self.set(rd, value)
        elif kind == "shift":
            value = {"slli": a * 2 ** imm, "srli": a // 2 ** imm, "srai": s32(a) // 2 ** imm}[name]
            self.set(rd, value)
        elif kind == "upper":
            self.set(rd, imm << 12 if name == "lui" else self.pc + (imm << 12))
        elif kind == "load":
            size = {"lb": 1, "lh": 2, "lw": 4, "lbu": 1, "lhu": 2}[name]
            addr = (a + imm) % MOD
            if addr % size:
                return "misaligned"
            raw = int.from_bytes(self.data[addr - DATA_BASE:addr - DATA_BASE + size], "little")
            self.set(rd, sext(raw, 8 * size) if name in ("lb", "lh") else raw)
        elif kind == "store":
            size = {"sb": 1, "sh": 2, "sw": 4}[name]
            addr = (a + imm) % MOD
            if addr % size:
                return "misaligned"
            raw = (b % (1 << (8 * size))).to_bytes(size, "little")
            self.data[addr - DATA_BASE:addr - DATA_BASE + size] = raw
        elif kind == "branch":
            taken = {
                "beq": a == b, "bne": a != b, "blt": s32(a) < s32(b),
                "bge": s32(a) >= s32(b), "bltu": a < b, "bgeu": a >= b,
            }[name]
            if taken:
                next_pc = (self.pc + imm) % MOD
                if next_pc % 4:
                    return "misaligned-target"
        elif kind == "jal":
            next_pc = (self.pc + imm) % MOD
            if next_pc % 4:
                return "misaligned-target"
            self.set(rd, self.pc + 4)
        elif kind == "jalr":
            next_pc = ((a + imm) % MOD) // 2 * 2
            if next_pc % 4:
                return "misaligned-target"
            self.set(rd, self.pc + 4)
        self.pc = next_pc
        return None


def random_word(rng: random.Random) -> int:
    if rng.random() < 0.5:
        return rng.choice(INTERESTING)
    return rng.getrandbits(32)


def random_case(rng: random.Random) -> Tuple[str, str, int, int, int, int, int]:
    """Return (kind, name, rd, rs1, rs2, imm, encoded word)."""
    kind = rng.choice(["r", "i", "shift", "upper", "load", "store", "branch", "jal", "jalr"])
    rd, rs1, rs2 = (rng.choice([0, 1, 2, 3]) if rng.random() < 0.6 else rng.randrange(32) for _ in range(3))
    imm = 0
    if kind in ("load", "store") and rs1 == 0:
        rs1 = rng.randrange(1, 32)  # the base register must be settable
    if kind == "r":
        name = rng.choice(list(rvenc.R_OPS))
        word = rvenc.r(name, rd, rs1, rs2)
    elif kind == "i":
        name = rng.choice(list(rvenc.I_OPS))
        imm = rng.choice([-2048, -1, 0, 1, 2047, rng.randrange(-2048, 2048)])
        word = rvenc.i(name, rd, rs1, imm)
    elif kind == "shift":
        name = rng.choice(["slli", "srli", "srai"])
        imm = rng.randrange(32)
        word = rvenc.shift_i(name, rd, rs1, imm)
    elif kind == "upper":
        name = rng.choice(["lui", "auipc"])
        imm = rng.choice([0, 1, 0x7FFFF, 0x80000, 0xFFFFF, rng.randrange(1 << 20)])
        word = getattr(rvenc, name)(rd, imm)
    elif kind in ("load", "store"):
        name = rng.choice(list(rvenc.LOADS if kind == "load" else rvenc.STORES))
        imm = rng.randrange(-8, 9)
        word = (rvenc.load(name, rd, rs1, imm) if kind == "load"
                else rvenc.store(name, rs2, rs1, imm))
    elif kind == "branch":
        name = rng.choice(list(rvenc.BRANCHES))
        imm = rng.choice([-4096, 4094, 8, -8, 2, -2, rng.randrange(-2048, 2048) * 2])
        word = rvenc.branch(name, rs1, rs2, imm)
    elif kind == "jal":
        name = "jal"
        imm = rng.choice([-(1 << 20), (1 << 20) - 2, 4, -4, 2, rng.randrange(-(1 << 19), 1 << 19) * 2])
        word = rvenc.jal(rd, imm)
    else:
        name = "jalr"
        imm = rng.randrange(-2048, 2048)
        word = rvenc.jalr(rd, rs1, imm)
    return kind, name, rd, rs1, rs2, imm, word


def prepare_registers(rng: random.Random, kind: str, regs: List[int], rs1: int) -> None:
    """Point rs1 at the data window for memory instructions so most accesses land in it."""
    if kind in ("load", "store"):
        regs[rs1] = DATA_BASE + 8 + rng.randrange(DATA_SIZE // 2)
    elif kind == "jalr" and rs1 and rng.random() < 0.5:
        regs[rs1] = CODE_PC + 4 * rng.randrange(1, 16) + rng.choice([0, 1])


@pytest.mark.parametrize("seed", SEEDS)
def test_random_instructions_match_oracle(seed: int) -> None:
    rng = random.Random(seed)
    for _ in range(CASES_PER_SEED):
        kind, name, rd, rs1, rs2, imm, word = random_case(rng)
        regs = [0] + [random_word(rng) for _ in range(31)]
        prepare_registers(rng, kind, regs, rs1)
        data = bytearray(rng.getrandbits(8) for _ in range(DATA_SIZE))

        mem = Memory(0x4000)
        mem.load_bytes(CODE_PC, word.to_bytes(4, "little"))
        mem.load_bytes(DATA_BASE, bytes(data))
        cpu = CPU(mem, pc=CODE_PC)
        for i in range(1, 32):
            cpu.regs.write(i, regs[i])

        oracle = Oracle(regs, CODE_PC, data)
        fault = oracle.run(kind, name, rd, rs1, rs2, imm)
        context = f"{name} rd={rd} rs1={rs1} rs2={rs2} imm={imm} word={word:#010x} regs={regs}"
        if fault == "misaligned":
            with pytest.raises(MisalignedAccess):
                cpu.step()
            continue
        if fault == "misaligned-target":
            with pytest.raises(InstructionAddressMisaligned):
                cpu.step()
            continue
        cpu.step()
        assert cpu.regs.regs[0] == 0, context
        assert cpu.regs.regs == oracle.regs, context
        assert cpu.pc == oracle.pc, context
        assert bytes(cpu.memory.data[DATA_BASE:DATA_BASE + DATA_SIZE]) == bytes(oracle.data), context
