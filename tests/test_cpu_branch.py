import pytest

import rvenc as e
from rv32.cpu import CPU, IllegalInstruction, InstructionAddressMisaligned
from rv32.memory import Memory

START = 0x100


def make(word, regs=None, pc=START, size=4096):
    cpu = CPU(Memory(size), pc=pc)
    cpu.memory.store(pc, 4, word)
    for reg, val in (regs or {}).items():
        cpu.regs.write(reg, val)
    return cpu


@pytest.mark.parametrize(
    "name,a,b,taken",
    [
        ("beq", 5, 5, True), ("beq", 5, 6, False),
        ("bne", 5, 6, True), ("bne", 5, 5, False),
        # -1 (0xFFFFFFFF) vs 1: signed and unsigned comparisons disagree
        ("blt", 0xFFFFFFFF, 1, True), ("bltu", 0xFFFFFFFF, 1, False),
        ("bge", 1, 0xFFFFFFFF, True), ("bgeu", 1, 0xFFFFFFFF, False),
        ("bge", 7, 7, True), ("bgeu", 7, 7, True),
        ("blt", 7, 7, False), ("bltu", 7, 7, False),
        ("blt", 0x80000000, 0x7FFFFFFF, True),
        ("bltu", 0x7FFFFFFF, 0x80000000, True),
    ],
)
def test_branch_conditions(name, a, b, taken):
    cpu = make(e.branch(name, 1, 2, 16), {1: a, 2: b})
    cpu.step()
    assert cpu.pc == (START + 16 if taken else START + 4)


def test_backward_branch_and_extreme_offsets():
    cpu = make(e.branch("beq", 0, 0, -8))
    cpu.step()
    assert cpu.pc == START - 8
    for off in (4092, -4096):
        cpu = make(e.branch("beq", 0, 0, off), pc=0x1800, size=0x2000)
        cpu.step()
        assert cpu.pc == 0x1800 + off


def test_branch_does_not_modify_registers():
    cpu = make(e.branch("bne", 1, 2, 8), {1: 1, 2: 2})
    before = [cpu.regs.read(i) for i in range(32)]
    cpu.step()
    assert [cpu.regs.read(i) for i in range(32)] == before


def test_untaken_misaligned_branch_is_fine_but_taken_faults():
    # offset 2 is a legal encoding but not a legal target without the C extension
    cpu = make(e.branch("bne", 1, 2, 2), {1: 1, 2: 1})
    cpu.step()
    assert cpu.pc == START + 4
    cpu = make(e.branch("beq", 1, 2, 2), {1: 1, 2: 1})
    with pytest.raises(InstructionAddressMisaligned) as exc:
        cpu.step()
    assert exc.value.target == START + 2 and cpu.pc == START


def test_reserved_branch_funct3_is_illegal():
    word = (e.branch("beq", 0, 0, 8) & ~(7 << 12)) | (2 << 12)
    cpu = make(word)
    with pytest.raises(IllegalInstruction):
        cpu.step()
    assert cpu.pc == START


def test_jal_links_and_jumps():
    cpu = make(e.jal(1, 0x20))
    cpu.step()
    assert cpu.pc == START + 0x20 and cpu.regs.read(1) == START + 4


def test_jal_backward_and_max_range():
    cpu = make(e.jal(1, -0x100000), pc=0x100000, size=0x100004)
    cpu.step()
    assert cpu.pc == 0
    cpu = make(e.jal(0, -4))
    cpu.step()
    assert cpu.pc == START - 4


def test_jal_to_x0_discards_link():
    cpu = make(e.jal(0, 8))
    cpu.step()
    assert cpu.pc == START + 8 and cpu.regs.read(0) == 0


def test_jal_wraps_pc_at_32_bits():
    cpu = CPU(Memory(4096), pc=0)
    cpu.memory.store(0, 4, e.jal(1, -4))
    cpu.step()
    assert cpu.pc == 0xFFFFFFFC and cpu.regs.read(1) == 4


def test_jal_misaligned_target_faults_without_linking():
    cpu = make(e.jal(1, 6))
    with pytest.raises(InstructionAddressMisaligned):
        cpu.step()
    assert cpu.regs.read(1) == 0 and cpu.pc == START


def test_jalr_clears_low_bit_of_target():
    cpu = make(e.jalr(1, 2, 1), {2: 0x200})
    cpu.step()
    assert cpu.pc == 0x200 and cpu.regs.read(1) == START + 4


def test_jalr_negative_immediate_and_wraparound():
    cpu = make(e.jalr(0, 2, -4), {2: 0x204})
    cpu.step()
    assert cpu.pc == 0x200
    cpu = make(e.jalr(0, 2, 4), {2: 0xFFFFFFFC})
    cpu.step()
    assert cpu.pc == 0


def test_jalr_same_register_reads_before_writing():
    cpu = make(e.jalr(1, 1, 8), {1: 0x300})
    cpu.step()
    assert cpu.pc == 0x308 and cpu.regs.read(1) == START + 4


def test_jalr_misaligned_target_faults_without_linking():
    cpu = make(e.jalr(1, 2, 2), {2: 0x200})
    with pytest.raises(InstructionAddressMisaligned):
        cpu.step()
    assert cpu.regs.read(1) == 0 and cpu.pc == START


def test_jalr_nonzero_funct3_is_illegal():
    cpu = make(e.jalr(1, 2, 0) | (1 << 12))
    with pytest.raises(IllegalInstruction):
        cpu.step()


def test_small_loop_runs_to_completion():
    # x1 = 3; loop: x2 += x1; x1 -= 1; bne x1, x0, loop
    cpu = CPU(Memory(4096))
    prog = [e.i("addi", 1, 0, 3), e.r("add", 2, 2, 1), e.i("addi", 1, 1, -1),
            e.branch("bne", 1, 0, -8)]
    for n, w in enumerate(prog):
        cpu.memory.store(4 * n, 4, w)
    for _ in range(1 + 3 * 3):
        cpu.step()
    assert cpu.regs.read(2) == 6 and cpu.pc == 16
