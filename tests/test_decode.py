import pytest

from rv32.decode import extract_fields


def test_add_x3_x1_x2():
    # add x3, x1, x2
    f = extract_fields(0x002081B3)
    assert (f.opcode, f.rd, f.funct3, f.rs1, f.rs2, f.funct7) == (0x33, 3, 0, 1, 2, 0)


def test_sub_sets_funct7():
    # sub x5, x6, x7
    f = extract_fields(0x407302B3)
    assert f.opcode == 0x33
    assert (f.rd, f.rs1, f.rs2) == (5, 6, 7)
    assert f.funct7 == 0x20


def test_addi_negative_immediate_bits_land_in_rs2_funct7():
    # addi x1, x0, -1 -> imm[11:0] = 0xFFF occupies bits 31:20
    f = extract_fields(0xFFF00093)
    assert f.opcode == 0x13
    assert f.rd == 1 and f.rs1 == 0
    assert f.rs2 == 0x1F and f.funct7 == 0x7F


def test_max_register_numbers():
    f = extract_fields(0xFFFFFFFF)
    assert f == (0x7F, 31, 7, 31, 31, 0x7F)


def test_zero_word():
    assert extract_fields(0) == (0, 0, 0, 0, 0, 0)


def test_funct3_isolated():
    # lw x1, 0(x2): funct3 = 2
    f = extract_fields(0x00012083)
    assert f.opcode == 0x03 and f.funct3 == 2 and f.rs1 == 2 and f.rd == 1


@pytest.mark.parametrize("bad", [-1, 1 << 32])
def test_rejects_out_of_range_words(bad):
    with pytest.raises(ValueError):
        extract_fields(bad)
