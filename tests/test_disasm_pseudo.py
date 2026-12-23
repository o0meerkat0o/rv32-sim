import pytest

from rv32.assembler import assemble
from rv32.disasm import disassemble


def _word(source: str) -> int:
    return assemble(source).words[0]


@pytest.mark.parametrize(
    "source, expected",
    [
        ("nop", "nop"),
        ("mv a0, a1", "mv a0, a1"),
        ("li a0, -1", "li a0, -1"),
        ("li t0, 2047", "li t0, 2047"),
        ("not a0, a1", "not a0, a1"),
        ("neg a0, a1", "neg a0, a1"),
        ("seqz a0, a1", "seqz a0, a1"),
        ("snez a0, a1", "snez a0, a1"),
        ("sltz a0, a1", "sltz a0, a1"),
        ("sgtz a0, a1", "sgtz a0, a1"),
        ("ret", "ret"),
        ("jr t1", "jr t1"),
        ("jalr t1", "jalr t1"),
    ],
)
def test_pseudo_spellings(source, expected):
    assert disassemble(_word(source), pseudo=True) == expected


def test_default_mode_is_unchanged():
    assert disassemble(0x00000013) == "addi zero, zero, 0"
    assert disassemble(0x00008067) == "jalr zero, 0(ra)"


def test_branch_and_jump_pseudos_keep_offsets():
    # beq a0, zero, +8 ; bne a0, zero, -4 ; jal zero, +16 ; jal ra, -8
    assert disassemble(0x00050463, pseudo=True) == "beqz a0, 8"
    assert disassemble(0xFE051EE3, pseudo=True) == "bnez a0, -4"
    assert disassemble(0x0100006F, pseudo=True) == "j 16"
    assert disassemble(0xFF9FF0EF, pseudo=True) == "jal -8"
    assert disassemble(0x00050463, pc=0x100, pseudo=True) == "beqz a0, 8 # 0x108"


def test_non_canonical_forms_stay_base_instructions():
    assert disassemble(0x00A58533, pseudo=True) == "add a0, a1, a0"
    # addi a0, a1, 5 (rs1 != x0, imm != 0) is not a pseudo
    assert disassemble(0x00558513, pseudo=True) == "addi a0, a1, 5"
    # beq a0, a1 has a non-zero rs2
    assert disassemble(0x00B50463, pseudo=True) == "beq a0, a1, 8"
    # jalr with a link register other than ra/zero or non-zero offset
    assert disassemble(0x00430567, pseudo=True) == "jalr a0, 4(t1)"
    # sltiu with imm 2 is not seqz; xori with imm 1 is not not
    assert disassemble(0x0025B513, pseudo=True) == "sltiu a0, a1, 2"
    assert disassemble(0x0015C513, pseudo=True) == "xori a0, a1, 1"


def test_writes_to_x0_still_render_as_pseudo():
    # addi zero, a1, 0 is "mv zero, a1", addi zero, zero, 5 is "li zero, 5"
    assert disassemble(0x00058013, pseudo=True) == "mv zero, a1"
    assert disassemble(0x00500013, pseudo=True) == "li zero, 5"


def test_invalid_words_still_become_data():
    assert disassemble(0xFFFFFFFF, pseudo=True) == ".word 0xffffffff"
    assert disassemble(0x00001067, pseudo=True) == ".word 0x00001067"


def test_out_of_range_word_rejected():
    with pytest.raises(ValueError):
        disassemble(1 << 32, pseudo=True)


@pytest.mark.parametrize(
    "source",
    [
        "nop", "mv a0, a1", "li a0, -2048", "not a2, a3", "neg a2, a3",
        "seqz a2, a3", "snez a2, a3", "sltz a2, a3", "sgtz a2, a3",
        "ret", "jr s1", "jalr s1", "beqz a0, 12", "bnez a0, -12", "j 20", "jal -20",
    ],
)
def test_pseudo_text_reassembles_to_same_word(source):
    word = _word(source)
    assert _word(disassemble(word, pseudo=True)) == word
