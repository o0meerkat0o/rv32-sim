import pytest

import rvenc as e
from rv32.cpu import CPU, IllegalInstruction, MisalignedAccess
from rv32.memory import Memory, MemoryError_

DATA = 0x400


def make(word, regs=None):
    cpu = CPU(Memory(4096))
    cpu.memory.store(0, 4, word)
    for reg, val in (regs or {}).items():
        cpu.regs.write(reg, val)
    return cpu


def test_lw_reads_little_endian_word():
    cpu = make(e.load("lw", 2, 1, 0), {1: DATA})
    cpu.memory.store(DATA, 4, 0xDEADBEEF)
    cpu.step()
    assert cpu.regs.read(2) == 0xDEADBEEF and cpu.pc == 4


def test_byte_loads_sign_and_zero_extend():
    for name, expected in (("lb", 0xFFFFFF80), ("lbu", 0x80)):
        cpu = make(e.load(name, 2, 1, 0), {1: DATA})
        cpu.memory.store(DATA, 1, 0x80)
        cpu.step()
        assert cpu.regs.read(2) == expected, name


def test_half_loads_sign_and_zero_extend():
    for name, expected in (("lh", 0xFFFF8001), ("lhu", 0x8001)):
        cpu = make(e.load(name, 2, 1, 0), {1: DATA})
        cpu.memory.store(DATA, 2, 0x8001)
        cpu.step()
        assert cpu.regs.read(2) == expected, name


def test_positive_values_not_extended():
    cpu = make(e.load("lb", 2, 1, 0), {1: DATA})
    cpu.memory.store(DATA, 1, 0x7F)
    cpu.step()
    assert cpu.regs.read(2) == 0x7F


def test_load_offset_is_signed():
    cpu = make(e.load("lw", 2, 1, -4), {1: DATA + 4})
    cpu.memory.store(DATA, 4, 0x12345678)
    cpu.step()
    assert cpu.regs.read(2) == 0x12345678


def test_load_into_x0_is_discarded():
    cpu = make(e.load("lw", 0, 1, 0), {1: DATA})
    cpu.memory.store(DATA, 4, 0xFFFFFFFF)
    cpu.step()
    assert cpu.regs.read(0) == 0


def test_load_can_overwrite_its_own_base_register():
    cpu = make(e.load("lw", 1, 1, 0), {1: DATA})
    cpu.memory.store(DATA, 4, 0x55)
    cpu.step()
    assert cpu.regs.read(1) == 0x55


def test_stores_write_only_their_width():
    cpu = make(e.store("sb", 2, 1, 0), {1: DATA, 2: 0xAABBCCDD})
    cpu.memory.store(DATA, 4, 0x11223344)
    cpu.step()
    assert cpu.memory.load(DATA, 4) == 0x112233DD
    cpu = make(e.store("sh", 2, 1, 0), {1: DATA, 2: 0xAABBCCDD})
    cpu.memory.store(DATA, 4, 0x11223344)
    cpu.step()
    assert cpu.memory.load(DATA, 4) == 0x1122CCDD
    cpu = make(e.store("sw", 2, 1, 0), {1: DATA, 2: 0xAABBCCDD})
    cpu.step()
    assert cpu.memory.load(DATA, 4) == 0xAABBCCDD


def test_store_immediate_split_encoding():
    # imm = -1 sets both halves of the split S-type immediate
    cpu = make(e.store("sw", 2, 1, -1 & ~3), {1: DATA + 8, 2: 7})
    cpu.step()
    assert cpu.memory.load(DATA + 4, 4) == 7
    # imm with bits in both fields: 0x7FC = 0b0111_1111_1100
    cpu = make(e.store("sw", 2, 1, 0x7FC), {1: 0, 2: 9})
    cpu.step()
    assert cpu.memory.load(0x7FC, 4) == 9


def test_store_of_x0_writes_zero():
    cpu = make(e.store("sw", 0, 1, 0), {1: DATA})
    cpu.memory.store(DATA, 4, 0xFFFFFFFF)
    cpu.step()
    assert cpu.memory.load(DATA, 4) == 0


def test_store_then_load_roundtrip_through_program():
    cpu = CPU(Memory(4096))
    prog = [e.store("sh", 2, 1, 2), e.load("lh", 3, 1, 2), e.load("lhu", 4, 1, 2)]
    for n, w in enumerate(prog):
        cpu.memory.store(4 * n, 4, w)
    cpu.regs.write(1, DATA)
    cpu.regs.write(2, 0xFFFF9876)
    for _ in prog:
        cpu.step()
    assert cpu.regs.read(3) == 0xFFFF9876
    assert cpu.regs.read(4) == 0x9876


def test_address_wraps_to_32_bits_and_faults_out_of_range():
    cpu = make(e.load("lw", 2, 1, -4), {1: 0})  # 0 - 4 wraps to 0xFFFFFFFC
    with pytest.raises(MemoryError_):
        cpu.step()
    assert cpu.pc == 0


@pytest.mark.parametrize(
    "word, base",
    [
        (e.load("lh", 2, 1, 0), DATA + 1),
        (e.load("lhu", 2, 1, 0), DATA + 1),
        (e.load("lw", 2, 1, 0), DATA + 2),
        (e.load("lw", 2, 1, 1), DATA),
        (e.store("sh", 2, 1, 0), DATA + 1),
        (e.store("sw", 2, 1, 0), DATA + 3),
    ],
)
def test_misaligned_access_raises_without_side_effects(word, base):
    cpu = make(word, {1: base, 2: 0x99})
    before = bytes(cpu.memory.data)
    with pytest.raises(MisalignedAccess):
        cpu.step()
    assert cpu.pc == 0
    assert bytes(cpu.memory.data) == before
    assert cpu.regs.read(2) == 0x99


def test_misaligned_exception_reports_address():
    cpu = make(e.load("lw", 2, 1, 0), {1: DATA + 2})
    with pytest.raises(MisalignedAccess) as exc:
        cpu.step()
    assert exc.value.addr == DATA + 2 and exc.value.size == 4


def test_bytes_never_misaligned():
    cpu = make(e.load("lb", 2, 1, 0), {1: DATA + 3})
    cpu.step()


@pytest.mark.parametrize(
    "word",
    [
        e.i_type(0, 1, 3, 2, 0x03),  # load funct3=3 (ld) is RV64
        e.i_type(0, 1, 6, 2, 0x03),
        e.r_type(0, 2, 1, 3, 0, 0x23),  # store funct3=3 (sd)
    ],
)
def test_reserved_load_store_widths_are_illegal(word):
    with pytest.raises(IllegalInstruction):
        make(word).step()
