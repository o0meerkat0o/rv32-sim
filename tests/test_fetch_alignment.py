"""Instruction fetch must fault on a pc that is not 4-byte aligned."""

import pytest

import rvenc as e
from rv32.cpu import CPU, InstructionAddressMisaligned
from rv32.memory import Memory
from rv32.pipeline import simulate


@pytest.mark.parametrize("pc", [1, 2, 3, 0x102, 0x1001])
def test_misaligned_start_pc_faults(pc):
    cpu = CPU(Memory(8192), pc=pc)
    cpu.memory.store(pc & ~3, 4, e.i("addi", 1, 0, 5))
    with pytest.raises(InstructionAddressMisaligned) as exc:
        cpu.step()
    assert exc.value.target == pc and exc.value.pc == pc


def test_fault_changes_no_state_and_counts_nothing():
    cpu = CPU(Memory(64), pc=2)
    cpu.regs.write(3, 7)
    with pytest.raises(InstructionAddressMisaligned):
        cpu.step()
    assert cpu.pc == 2 and cpu.regs.read(3) == 7
    assert cpu.stats.instructions == 0 and not cpu.halted


def test_misaligned_pc_checked_before_range():
    # A misaligned pc past the end of memory reports the alignment fault.
    cpu = CPU(Memory(64), pc=0x1002)
    with pytest.raises(InstructionAddressMisaligned):
        cpu.step()


def test_aligned_pc_still_runs():
    cpu = CPU(Memory(64), pc=8)
    cpu.memory.store(8, 4, e.i("addi", 1, 0, 5))
    cpu.step()
    assert cpu.regs.read(1) == 5 and cpu.pc == 12


def test_pipeline_propagates_fetch_fault():
    cpu = CPU(Memory(64), pc=6)
    with pytest.raises(InstructionAddressMisaligned):
        simulate(cpu)
