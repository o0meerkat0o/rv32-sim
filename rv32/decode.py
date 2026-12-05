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
