import pytest

import rvenc as e
from rv32.assembler import assemble
from rv32.cpu import CPU, SYS_EXIT, IllegalInstruction, MisalignedAccess
from rv32.memory import Memory
from rv32.timing import UNIT_MODEL, CycleModel, InstrClass, Stats, classify


def make_cpu(words, model=None):
    cpu = CPU(Memory(4096), cycle_model=model)
    for n, w in enumerate(words):
        cpu.memory.store(4 * n, 4, w)
    return cpu


@pytest.mark.parametrize("opcode,kind", [
    (0x33, InstrClass.ALU), (0x13, InstrClass.ALU),
    (0x37, InstrClass.UPPER), (0x17, InstrClass.UPPER),
    (0x03, InstrClass.LOAD), (0x23, InstrClass.STORE),
    (0x63, InstrClass.BRANCH), (0x6F, InstrClass.JUMP),
    (0x67, InstrClass.JUMP), (0x73, InstrClass.SYSTEM),
])
def test_classify(opcode, kind):
    assert classify(opcode) is kind


def test_classify_unknown_opcode():
    with pytest.raises(KeyError):
        classify(0x7F)


def test_default_cpu_uses_unit_model():
    cpu = make_cpu([e.i("addi", 1, 0, 1), e.load("lw", 2, 0, 0)])
    assert cpu.cycle_model is UNIT_MODEL
    cpu.step()
    cpu.step()
    assert cpu.stats.instructions == 2
    assert cpu.stats.cycles == 2
    assert cpu.stats.cpi == 1.0


def test_load_costs_more_with_default_model():
    cpu = make_cpu([e.load("lw", 1, 0, 0), e.i("addi", 2, 0, 1)], CycleModel())
    cpu.step()
    assert cpu.stats.cycles == 2
    cpu.step()
    assert cpu.stats.cycles == 3
    assert cpu.stats.by_class[InstrClass.LOAD] == 1
    assert cpu.stats.by_class[InstrClass.ALU] == 1


def test_taken_branch_pays_penalty_not_taken_does_not():
    model = CycleModel(branch=1, taken_branch_penalty=3)
    taken = make_cpu([e.branch("beq", 0, 0, 8)], model)
    taken.step()
    assert taken.stats.cycles == 4
    not_taken = make_cpu([e.branch("bne", 0, 0, 8)], model)
    not_taken.step()
    assert not_taken.stats.cycles == 1


def test_branch_to_next_instruction_still_counts_as_taken():
    cpu = make_cpu([e.branch("beq", 0, 0, 4)], CycleModel(taken_branch_penalty=2))
    cpu.step()
    assert cpu.pc == 4
    assert cpu.stats.cycles == 3


def test_jumps_and_upper_and_store_use_their_own_costs():
    model = CycleModel(jump=4, upper=5, store=6)
    cpu = make_cpu([e.jal(1, 4), e.lui(2, 1), e.store("sw", 0, 0, 64)], model)
    for _ in range(3):
        cpu.step()
    assert cpu.stats.cycles == 15


def test_x0_destination_still_counts():
    cpu = make_cpu([e.i("addi", 0, 0, 5)])
    cpu.step()
    assert cpu.stats.instructions == 1 and cpu.regs.read(0) == 0


def test_halting_ecall_is_counted_with_system_cost():
    cpu = make_cpu([e.ECALL], CycleModel(system=7))
    cpu.regs.write(17, SYS_EXIT)
    cpu.step()
    assert cpu.halted
    assert cpu.stats.instructions == 1 and cpu.stats.cycles == 7


def test_faulting_instructions_are_not_counted():
    cpu = make_cpu([e.load("lw", 1, 0, 2)])
    with pytest.raises(MisalignedAccess):
        cpu.step()
    assert cpu.stats.instructions == 0 and cpu.stats.cycles == 0
    bad = make_cpu([0x00000000])
    with pytest.raises(IllegalInstruction):
        bad.step()
    assert bad.stats.instructions == 0


def test_run_totals_match_instruction_count():
    prog = assemble("""\
  li a0, 5
  li a1, 0
loop:
  add a1, a1, a0
  addi a0, a0, -1
  bnez a0, loop
  li a7, 93
  ecall
""")
    cpu = CPU(Memory(4096), cycle_model=CycleModel())
    cpu.memory.load_bytes(0, prog.to_bytes())
    executed = cpu.run()
    assert executed == cpu.stats.instructions == 2 + 5 * 3 + 2
    assert cpu.stats.cycles == executed + 4  # four taken branches
    assert cpu.stats.by_class[InstrClass.BRANCH] == 5


def test_cpi_is_zero_before_any_instruction():
    assert Stats().cpi == 0.0


def test_negative_cycle_counts_rejected():
    with pytest.raises(ValueError):
        CycleModel(load=-1)


def test_zero_cycle_classes_allowed():
    cpu = make_cpu([e.i("addi", 1, 0, 1)], CycleModel(alu=0))
    cpu.step()
    assert cpu.stats.cycles == 0 and cpu.stats.cpi == 0.0
