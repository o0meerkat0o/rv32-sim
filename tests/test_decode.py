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


# ---- immediates -------------------------------------------------------------
# Independent encoders (written from the ISA manual's bit layouts) so the
# decoders are checked by round trip rather than against themselves.
from rv32.decode import imm_b, imm_i, imm_j, imm_s, imm_u


def enc_i(imm, rs1=1, funct3=0, rd=2, opcode=0x13):
    return ((imm & 0xFFF) << 20) | (rs1 << 15) | (funct3 << 12) | (rd << 7) | opcode


def enc_s(imm, rs2=2, rs1=1, funct3=2, opcode=0x23):
    imm &= 0xFFF
    return ((imm >> 5) << 25) | (rs2 << 20) | (rs1 << 15) | (funct3 << 12) | ((imm & 0x1F) << 7) | opcode


def enc_b(imm, rs2=2, rs1=1, funct3=0, opcode=0x63):
    imm &= 0x1FFF
    return (
        ((imm >> 12) & 1) << 31
        | ((imm >> 5) & 0x3F) << 25
        | rs2 << 20 | rs1 << 15 | funct3 << 12
        | ((imm >> 1) & 0xF) << 8
        | ((imm >> 11) & 1) << 7
        | opcode
    )


def enc_u(imm20, rd=1, opcode=0x37):
    return ((imm20 & 0xFFFFF) << 12) | (rd << 7) | opcode


def enc_j(imm, rd=1, opcode=0x6F):
    imm &= 0x1FFFFF
    return (
        ((imm >> 20) & 1) << 31
        | ((imm >> 1) & 0x3FF) << 21
        | ((imm >> 11) & 1) << 20
        | ((imm >> 12) & 0xFF) << 12
        | rd << 7
        | opcode
    )


def test_imm_i_known_values():
    assert imm_i(0xFFF00093) == -1          # addi x1, x0, -1
    assert imm_i(0x7FF00093) == 2047
    assert imm_i(0x80000093) == -2048


def test_imm_s_known_value():
    # sw x2, -4(x1)
    assert imm_s(enc_s(-4)) == -4


def test_imm_b_known_value():
    # beq x1, x2, -8 : 0xFE208CE3
    assert imm_b(0xFE208CE3) == -8


def test_imm_j_known_value():
    # jal x1, 2048 : 0x001000EF
    assert imm_j(0x001000EF) == 2048


def test_imm_u_is_signed_and_low_bits_zero():
    assert imm_u(0x12345037) == 0x12345000
    assert imm_u(0xFFFFF037) == -4096       # top bit set -> negative
    assert imm_u(0x80000037) == -(1 << 31)
    assert imm_u(0x12345037) & 0xFFF == 0


@pytest.mark.parametrize("imm", [0, 1, -1, 2047, -2048, 0x7FF, -0x7FF])
def test_imm_i_s_roundtrip(imm):
    assert imm_i(enc_i(imm)) == imm
    assert imm_s(enc_s(imm)) == imm


@pytest.mark.parametrize("imm", [0, 2, -2, 4094, -4096, 2046, -2048, 0x7FE, -0x7FE, 0xAAA & ~1, 0x555 & ~1])
def test_imm_b_roundtrip(imm):
    assert imm_b(enc_b(imm)) == imm


@pytest.mark.parametrize("imm", [0, 2, -2, (1 << 20) - 2, -(1 << 20), 0x7FE, 0x800, -0x800, 0xFF000, 0x55554 & ~1])
def test_imm_j_roundtrip(imm):
    assert imm_j(enc_j(imm)) == imm


def test_b_and_j_immediates_always_even():
    for w in (0xFFFFFFFF, 0x12345678, 0xDEADBEEF):
        assert imm_b(w) % 2 == 0
        assert imm_j(w) % 2 == 0


def test_imm_b_bit_positions_independent():
    # Each encoded bit should move only its own immediate bit.
    for bit in range(1, 12):
        assert imm_b(enc_b(1 << bit)) == 1 << bit
    assert imm_b(enc_b(-4096)) == -4096     # only sign bit (imm[12]) set


def test_imm_j_bit_positions_independent():
    for bit in range(1, 20):
        assert imm_j(enc_j(1 << bit)) == 1 << bit
    assert imm_j(enc_j(-(1 << 20))) == -(1 << 20)
