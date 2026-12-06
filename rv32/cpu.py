"""Single-step RV32I execution core."""

from __future__ import annotations

from rv32.decode import MASK32, extract_fields, imm_i, imm_u
from rv32.memory import Memory
from rv32.regfile import RegisterFile


class IllegalInstruction(Exception):
    """Raised when the fetched word is not a valid RV32I instruction."""

    def __init__(self, word: int, pc: int) -> None:
        super().__init__(f"illegal instruction {word:#010x} at pc={pc:#x}")
        self.word = word
        self.pc = pc


def _signed(value: int) -> int:
    """Reinterpret a 32-bit unsigned value as two's-complement signed."""
    return value - (1 << 32) if value & 0x80000000 else value


def _alu(funct3: int, funct7: int, a: int, b: int, *, immediate: bool) -> int | None:
    """Compute an OP / OP-IMM result from unsigned 32-bit operands.

    Returns None for encodings that do not exist. For the immediate form,
    `b` is the immediate masked to 32 bits and only funct7 bit 5 matters for
    right shifts (SUB has no immediate form).
    """
    if funct3 == 0:
        if immediate or funct7 == 0x00:
            return (a + b) & MASK32
        if funct7 == 0x20:
            return (a - b) & MASK32
        return None
    if funct3 == 1:  # SLL / SLLI: shift amount is the low 5 bits
        return (a << (b & 31)) & MASK32 if funct7 == 0x00 else None
    if funct3 == 2:  # SLT / SLTI
        return int(_signed(a) < _signed(b)) if immediate or funct7 == 0 else None
    if funct3 == 3:  # SLTU / SLTIU: immediate is sign-extended, then compared unsigned
        return int(a < b) if immediate or funct7 == 0 else None
    if funct3 == 4:
        return a ^ b if immediate or funct7 == 0 else None
    if funct3 == 5:
        if funct7 == 0x00:
            return a >> (b & 31)
        if funct7 == 0x20:
            return (_signed(a) >> (b & 31)) & MASK32
        return None
    if funct3 == 6:
        return a | b if immediate or funct7 == 0 else None
    return a & b if immediate or funct7 == 0 else None


class CPU:
    """Architectural state plus a `step` that executes one instruction."""

    def __init__(self, memory: Memory | None = None, pc: int = 0) -> None:
        self.memory = memory if memory is not None else Memory()
        self.regs = RegisterFile()
        self.pc = pc

    def step(self) -> None:
        """Fetch, decode and execute the instruction at pc."""
        word = self.memory.load(self.pc, 4)
        f = extract_fields(word)
        next_pc = (self.pc + 4) & MASK32
        op = f.opcode

        if op == 0x33:  # register-register
            result = _alu(
                f.funct3, f.funct7,
                self.regs.read(f.rs1), self.regs.read(f.rs2),
                immediate=False,
            )
            if result is None:
                raise IllegalInstruction(word, self.pc)
            self.regs.write(f.rd, result)
        elif op == 0x13:  # register-immediate
            # For shifts the "immediate" is shamt = word[24:20]; funct7 selects
            # logical/arithmetic. For everything else funct7 is part of imm.
            funct7 = f.funct7 if f.funct3 in (1, 5) else 0
            result = _alu(
                f.funct3, funct7,
                self.regs.read(f.rs1), imm_i(word) & MASK32,
                immediate=True,
            )
            if result is None:
                raise IllegalInstruction(word, self.pc)
            self.regs.write(f.rd, result)
        elif op == 0x37:  # LUI
            self.regs.write(f.rd, imm_u(word) & MASK32)
        elif op == 0x17:  # AUIPC
            self.regs.write(f.rd, (self.pc + imm_u(word)) & MASK32)
        else:
            raise IllegalInstruction(word, self.pc)

        self.pc = next_pc
