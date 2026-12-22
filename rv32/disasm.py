"""Disassembler: turn RV32I instruction words into assembly text."""

from __future__ import annotations

from rv32.decode import extract_fields, imm_b, imm_i, imm_j, imm_s, imm_u
from rv32.regfile import ABI_NAMES

_OP_REG = {
    (0, 0x00): "add", (0, 0x20): "sub", (1, 0x00): "sll", (2, 0x00): "slt",
    (3, 0x00): "sltu", (4, 0x00): "xor", (5, 0x00): "srl", (5, 0x20): "sra",
    (6, 0x00): "or", (7, 0x00): "and",
}
_OP_IMM = {
    0: "addi", 2: "slti", 3: "sltiu", 4: "xori", 6: "ori", 7: "andi",
}
_LOADS = {0: "lb", 1: "lh", 2: "lw", 4: "lbu", 5: "lhu"}
_STORES = {0: "sb", 1: "sh", 2: "sw"}
_BRANCHES = {0: "beq", 1: "bne", 4: "blt", 5: "bge", 6: "bltu", 7: "bgeu"}


def reg_name(i: int) -> str:
    """ABI name of register i."""
    return ABI_NAMES[i]


def _fence_set_name(bits: int) -> str:
    return "".join(letter for letter, bit in (("i", 8), ("o", 4), ("r", 2), ("w", 1)) if bits & bit)


def _disassemble_fence(word: int) -> str:
    """Name a FENCE, showing the pred/succ sets unless they are the default iorw."""
    fm, pred, succ = word >> 28, (word >> 24) & 0xF, (word >> 20) & 0xF
    if fm == 8 and pred == 3 and succ == 3:
        return "fence.tso"
    if fm != 0 or not pred or not succ or (pred, succ) == (15, 15):
        return "fence"
    return f"fence {_fence_set_name(pred)}, {_fence_set_name(succ)}"


def disassemble(word: int, pc: int | None = None) -> str:
    """Return assembly text for one instruction word.

    Branch and jump offsets are shown as signed byte offsets; when pc is
    given, the absolute target is appended as a comment. Words that are not
    valid RV32I instructions render as ``.word 0x...``.
    """
    f = extract_fields(word)
    rd, rs1, rs2 = reg_name(f.rd), reg_name(f.rs1), reg_name(f.rs2)
    op = f.opcode

    def target(off: int) -> str:
        if pc is None:
            return str(off)
        return f"{off} # {(pc + off) & 0xFFFFFFFF:#x}"

    text: str | None = None
    if op == 0x33:
        name = _OP_REG.get((f.funct3, f.funct7))
        if name:
            text = f"{name} {rd}, {rs1}, {rs2}"
    elif op == 0x13:
        if f.funct3 == 1 and f.funct7 == 0x00:
            text = f"slli {rd}, {rs1}, {f.rs2}"
        elif f.funct3 == 5 and f.funct7 in (0x00, 0x20):
            name = "srli" if f.funct7 == 0 else "srai"
            text = f"{name} {rd}, {rs1}, {f.rs2}"
        elif f.funct3 in _OP_IMM:
            text = f"{_OP_IMM[f.funct3]} {rd}, {rs1}, {imm_i(word)}"
    elif op == 0x03 and f.funct3 in _LOADS:
        text = f"{_LOADS[f.funct3]} {rd}, {imm_i(word)}({rs1})"
    elif op == 0x23 and f.funct3 in _STORES:
        text = f"{_STORES[f.funct3]} {rs2}, {imm_s(word)}({rs1})"
    elif op == 0x63 and f.funct3 in _BRANCHES:
        text = f"{_BRANCHES[f.funct3]} {rs1}, {rs2}, {target(imm_b(word))}"
    elif op == 0x6F:
        text = f"jal {rd}, {target(imm_j(word))}"
    elif op == 0x67 and f.funct3 == 0:
        text = f"jalr {rd}, {imm_i(word)}({rs1})"
    elif op == 0x37:
        text = f"lui {rd}, {(imm_u(word) >> 12) & 0xFFFFF:#x}"
    elif op == 0x17:
        text = f"auipc {rd}, {(imm_u(word) >> 12) & 0xFFFFF:#x}"
    elif op == 0x0F and f.funct3 == 0:
        text = _disassemble_fence(word)
    elif op == 0x73 and f.rd == 0 and f.rs1 == 0 and f.funct3 == 0:
        if word >> 20 == 0:
            text = "ecall"
        elif word >> 20 == 1:
            text = "ebreak"
    return text if text is not None else f".word {word:#010x}"
