import pytest

from rv32.asm_parse import AsmError
from rv32.assembler import assemble




def test_equ_in_immediates_and_data():
    prog = assemble("""
        .equ COUNT, 5
        .set MASK, 0xFF
        addi t0, zero, COUNT
        andi t1, t0, MASK
        .data
        .word COUNT, MASK
    """)
    assert prog.words[0] == assemble("addi t0, zero, 5\nandi t1, t0, 255").words[0]
    assert prog.words[1] == assemble("addi t0, zero, 5\nandi t1, t0, 255").words[1]
    assert prog.data == bytes.fromhex("05000000 FF000000")


def test_equ_sizes_li_and_wraps_like_numbers():
    big = assemble(".equ BIG, 0x12345678\nli a0, BIG")
    assert len(big.words) == 2
    assert big.words == assemble("li a0, 0x12345678").words
    small = assemble(".equ NEG, -1\nli a0, NEG")
    assert small.words == assemble("li a0, -1").words


def test_equ_in_memory_offset_and_reloc():
    src = ".equ OFF, 12\nlw a0, OFF(sp)\nlui a1, %hi(OFF)\naddi a1, a1, %lo(OFF)"
    assert assemble(src).words == assemble(
        "lw a0, 12(sp)\nlui a1, %hi(12)\naddi a1, a1, %lo(12)").words


def test_equ_may_use_earlier_constant():
    prog = assemble(".equ A, 4\n.equ B, A\naddi t0, zero, B")
    assert prog.words == assemble("addi t0, zero, 4").words


def test_equ_does_not_move_labels_or_addresses():
    prog = assemble("start: .equ X, 1\nnop\nend: nop")
    assert prog.symbols == {"start": 0, "end": 4}


@pytest.mark.parametrize("src", [
    ".equ A, 1\n.equ A, 2",          # redefinition
    "A: nop\n.equ A, 2",             # clashes with earlier label
    ".equ A, 2\nA: nop",             # clashes with later label
    ".equ A",                        # missing value
    ".equ A, 1, 2",                  # too many operands
    ".equ 5, 1",                     # name is not a symbol
    ".equ A, B",                     # value is not a known constant
    "addi t0, zero, LATER\n.equ LATER, 1",  # used before definition
])
def test_equ_errors(src):
    with pytest.raises(AsmError):
        assemble(src)
