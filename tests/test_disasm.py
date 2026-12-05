import pytest

from rv32.disasm import disassemble


@pytest.mark.parametrize(
    "word, text",
    [
        (0x002081B3, "add gp, ra, sp"),
        (0x407302B3, "sub t0, t1, t2"),
        (0x0020D1B3, "srl gp, ra, sp"),
        (0x4020D1B3, "sra gp, ra, sp"),
        (0xFFF00093, "addi ra, zero, -1"),
        (0x00000013, "addi zero, zero, 0"),
        (0x00309093, "slli ra, ra, 3"),
        (0x0030D093, "srli ra, ra, 3"),
        (0x4030D093, "srai ra, ra, 3"),
        (0x00012083, "lw ra, 0(sp)"),
        (0xFFC12083, "lw ra, -4(sp)"),
        (0x00014083, "lbu ra, 0(sp)"),
        (0xFE112E23, "sw ra, -4(sp)"),
        (0x00100073, "ebreak"),
        (0x00000073, "ecall"),
        (0x000010B7, "lui ra, 0x1"),
        (0xFFFFF0B7, "lui ra, 0xfffff"),
        (0x00001097, "auipc ra, 0x1"),
        (0x00008067, "jalr zero, 0(ra)"),
    ],
)
def test_known_encodings(word, text):
    assert disassemble(word) == text


def test_branch_offsets_signed_and_target_comment():
    # beq x1, x2, -8
    assert disassemble(0xFE208CE3) == "beq ra, sp, -8"
    assert disassemble(0xFE208CE3, pc=0x100) == "beq ra, sp, -8 # 0xf8"


def test_jal_target_wraps_to_32_bits():
    # jal x1, -4 at pc 0 wraps to 0xfffffffc
    assert disassemble(0xFFDFF0EF, pc=0) == "jal ra, -4 # 0xfffffffc"


@pytest.mark.parametrize(
    "word",
    [
        0x00000000,  # all zero is illegal
        0xFFFFFFFF,
        0x40001033,  # sll with funct7 != 0
        0x00003003,  # load funct3=3 (ld) not in RV32I
        0x00003023,  # store funct3=3 not in RV32I
        0x00002063,  # branch funct3=2 reserved
        0x00001067,  # jalr with funct3 != 0
        0x00200073,  # system imm=2
        0x001000F3,  # ebreak encoding with rd != 0
    ],
)
def test_invalid_words_become_data(word):
    assert disassemble(word) == f".word {word:#010x}"


def test_out_of_range_word_rejected():
    with pytest.raises(ValueError):
        disassemble(1 << 32)
