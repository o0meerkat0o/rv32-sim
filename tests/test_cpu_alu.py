import pytest

import rvenc as e
from rv32.cpu import CPU, IllegalInstruction
from rv32.memory import Memory


def run(words, setup=None, pc=0):
    """Load words at pc, apply register setup, execute them all, return cpu."""
    cpu = CPU(Memory(4096), pc=pc)
    for n, w in enumerate(words):
        cpu.memory.store(pc + 4 * n, 4, w)
    for reg, val in (setup or {}).items():
        cpu.regs.write(reg, val)
    for _ in words:
        cpu.step()
    return cpu


def reg_op(name, a, b):
    return run([e.r(name, 3, 1, 2)], {1: a, 2: b}).regs.read(3)


def imm_op(name, a, imm):
    return run([e.i(name, 3, 1, imm)], {1: a}).regs.read(3)


def test_pc_advances_by_four():
    assert run([e.i("addi", 1, 0, 1)] * 3).pc == 12


def test_add_wraps_at_32_bits():
    assert reg_op("add", 0xFFFFFFFF, 1) == 0
    assert reg_op("add", 0x7FFFFFFF, 1) == 0x80000000


def test_sub_wraps_below_zero():
    assert reg_op("sub", 0, 1) == 0xFFFFFFFF
    assert reg_op("sub", 5, 3) == 2


def test_addi_sign_extends_immediate():
    assert imm_op("addi", 10, -1) == 9
    assert imm_op("addi", 0, -2048) == 0xFFFFF800
    assert imm_op("addi", 0, 2047) == 2047


def test_logic_ops():
    assert reg_op("and", 0xF0F0F0F0, 0xFF00FF00) == 0xF000F000
    assert reg_op("or", 0xF0F0F0F0, 0x0F0F0F0F) == 0xFFFFFFFF
    assert reg_op("xor", 0xFFFF0000, 0xFF00FF00) == 0x00FFFF00


def test_logic_immediates_sign_extend():
    assert imm_op("andi", 0x12345678, -1) == 0x12345678
    assert imm_op("ori", 0, -1) == 0xFFFFFFFF
    assert imm_op("xori", 0x0000FFFF, -1) == 0xFFFF0000  # xori -1 is bitwise NOT


def test_sll_uses_low_five_bits_of_rs2():
    assert reg_op("sll", 1, 31) == 0x80000000
    assert reg_op("sll", 1, 32) == 1  # shift amount 32 & 31 == 0
    assert reg_op("sll", 1, 0xFFFFFFE1) == 2  # only low 5 bits (1) count
    assert reg_op("sll", 0xFFFFFFFF, 4) == 0xFFFFFFF0  # bits shifted out are lost


def test_srl_is_logical_sra_is_arithmetic():
    assert reg_op("srl", 0x80000000, 31) == 1
    assert reg_op("sra", 0x80000000, 31) == 0xFFFFFFFF
    assert reg_op("sra", 0x40000000, 30) == 1
    assert reg_op("sra", 0xFFFFFFF0, 36) == 0xFFFFFFFF  # amount 36 & 31 == 4
    assert reg_op("srl", 0xFFFFFFF0, 36) == 0x0FFFFFFF


@pytest.mark.parametrize("shamt", [0, 1, 17, 31])
def test_shift_immediates(shamt):
    assert run([e.shift_i("slli", 3, 1, shamt)], {1: 0x80000001}).regs.read(3) == (
        (0x80000001 << shamt) & 0xFFFFFFFF
    )
    assert run([e.shift_i("srli", 3, 1, shamt)], {1: 0x80000001}).regs.read(3) == (
        0x80000001 >> shamt
    )
    expected = ((0x80000001 - (1 << 32)) >> shamt) & 0xFFFFFFFF
    assert run([e.shift_i("srai", 3, 1, shamt)], {1: 0x80000001}).regs.read(3) == expected


def test_slt_signed_vs_sltu_unsigned():
    assert reg_op("slt", 0xFFFFFFFF, 0) == 1  # -1 < 0
    assert reg_op("sltu", 0xFFFFFFFF, 0) == 0  # 4294967295 > 0
    assert reg_op("slt", 0x80000000, 0x7FFFFFFF) == 1
    assert reg_op("sltu", 0x80000000, 0x7FFFFFFF) == 0
    assert reg_op("slt", 5, 5) == 0
    assert reg_op("sltu", 5, 5) == 0


def test_slti_sltiu_immediate_is_sign_extended_first():
    assert imm_op("slti", 0xFFFFFFFE, -1) == 1  # -2 < -1
    assert imm_op("slti", 0, -1) == 0
    # sltiu compares against the sign-extended immediate as unsigned:
    assert imm_op("sltiu", 5, -1) == 1  # 5 < 0xFFFFFFFF
    assert imm_op("sltiu", 0xFFFFFFFF, -1) == 0
    assert imm_op("sltiu", 0, 1) == 1  # the classic seqz idiom: sltiu rd, rs, 1
    assert imm_op("sltiu", 1, 1) == 0


def test_writes_to_x0_are_discarded():
    cpu = run([e.i("addi", 0, 0, 123), e.r("add", 0, 1, 1)], {1: 7})
    assert cpu.regs.read(0) == 0


def test_rd_may_alias_sources():
    cpu = run([e.r("add", 1, 1, 1)], {1: 21})
    assert cpu.regs.read(1) == 42


def test_nop_changes_nothing_but_pc():
    cpu = run([e.i("addi", 0, 0, 0)], {5: 99})
    assert cpu.regs.read(5) == 99 and cpu.pc == 4


def test_lui_places_immediate_in_upper_bits():
    assert run([e.lui(1, 0x12345)]).regs.read(1) == 0x12345000
    assert run([e.lui(1, 0xFFFFF)]).regs.read(1) == 0xFFFFF000
    assert run([e.lui(1, 0)], {1: 77}).regs.read(1) == 0


def test_lui_addi_builds_constant_with_negative_low_part():
    # li x1, 0x12345FFF: low 12 bits as signed is -1, so upper part is +1
    cpu = run([e.lui(1, 0x12346), e.i("addi", 1, 1, -1)])
    assert cpu.regs.read(1) == 0x12345FFF


def test_auipc_adds_to_pc():
    assert run([e.auipc(1, 1)], pc=0x100).regs.read(1) == 0x1100
    assert run([e.auipc(1, 0)], pc=0x100).regs.read(1) == 0x100


def test_auipc_wraps_32_bits():
    cpu = CPU(Memory(16), pc=0)
    cpu.pc = 0xFFFFF000  # not fetchable from a small memory; just test the wrap
    cpu.memory = _FakeMem(e.auipc(1, 0x2))
    cpu.step()
    assert cpu.regs.read(1) == 0x1000


def test_pc_wraps_after_last_word():
    cpu = CPU(Memory(16), pc=0)
    cpu.memory = _FakeMem(e.i("addi", 1, 0, 1))
    cpu.pc = 0xFFFFFFFC
    cpu.step()
    assert cpu.pc == 0


class _FakeMem:
    """Memory stand-in that returns one instruction word for any fetch."""

    def __init__(self, word):
        self.word = word

    def load(self, addr, n, signed=False):
        return self.word


@pytest.mark.parametrize(
    "word",
    [
        0x00000000,  # all zeros
        e.r_type(0x20, 2, 1, 1, 3),  # sll with bad funct7
        e.r_type(0x01, 2, 1, 0, 3),  # funct7 0x01 is M-extension: not RV32I
        e.r_type(0x20, 2, 1, 4, 3),  # xor with funct7 0x20
        e.r_type(0x20, 3, 1, 1, 2, 0x13),  # slli with funct7 0x20
        e.r_type(0x01, 3, 1, 5, 2, 0x13),  # srli with bad funct7
    ],
)
def test_illegal_encodings_raise(word):
    cpu = CPU(Memory(64))
    cpu.memory.store(0, 4, word)
    with pytest.raises(IllegalInstruction) as exc:
        cpu.step()
    assert exc.value.word == word and exc.value.pc == 0
