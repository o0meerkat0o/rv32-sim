"""Instruction field extraction for 32-bit RV32I instruction words."""

from typing import NamedTuple

MASK32 = 0xFFFFFFFF


class Fields(NamedTuple):
    """The fixed-position fields shared by all RV32I instruction formats."""

    opcode: int
    rd: int
    funct3: int
    rs1: int
    rs2: int
    funct7: int


def extract_fields(word: int) -> Fields:
    """Split an instruction word into its raw fields.

    Not every field is meaningful for every format (a U-type instruction has
    no rs1, for example); the bits are returned regardless, as the hardware
    would route them.
    """
    if not 0 <= word <= MASK32:
        raise ValueError(f"instruction word out of 32-bit range: {word:#x}")
    return Fields(
        opcode=word & 0x7F,
        rd=(word >> 7) & 0x1F,
        funct3=(word >> 12) & 0x7,
        rs1=(word >> 15) & 0x1F,
        rs2=(word >> 20) & 0x1F,
        funct7=(word >> 25) & 0x7F,
    )


def _sign_extend(value: int, bits: int) -> int:
    """Interpret the low `bits` bits of value as a two's-complement number."""
    sign = 1 << (bits - 1)
    return (value & (sign - 1)) - (value & sign)


def imm_i(word: int) -> int:
    """I-type immediate: imm[11:0] = word[31:20], sign-extended."""
    return _sign_extend(word >> 20, 12)


def imm_s(word: int) -> int:
    """S-type immediate: imm[11:5] = word[31:25], imm[4:0] = word[11:7]."""
    return _sign_extend(((word >> 25) << 5) | ((word >> 7) & 0x1F), 12)


def imm_b(word: int) -> int:
    """B-type immediate (branch offset, always even).

    imm[12|10:5] = word[31:25], imm[4:1|11] = word[11:7], imm[0] = 0.
    """
    value = (
        ((word >> 31) & 1) << 12
        | ((word >> 7) & 1) << 11
        | ((word >> 25) & 0x3F) << 5
        | ((word >> 8) & 0xF) << 1
    )
    return _sign_extend(value, 13)


def imm_u(word: int) -> int:
    """U-type immediate: word[31:12] placed in bits 31:12, as a signed value."""
    return _sign_extend(word & 0xFFFFF000, 32)


def imm_j(word: int) -> int:
    """J-type immediate (jump offset, always even).

    imm[20|10:1|11|19:12] = word[31:12], imm[0] = 0.
    """
    value = (
        ((word >> 31) & 1) << 20
        | ((word >> 12) & 0xFF) << 12
        | ((word >> 20) & 1) << 11
        | ((word >> 21) & 0x3FF) << 1
    )
    return _sign_extend(value, 21)
