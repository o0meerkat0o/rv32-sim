"""FENCE is a no-op on a single hart, but it must decode, assemble and retire."""

import pytest

import rvenc as e
from rv32.assembler import assemble
from rv32.cpu import CPU, SYS_EXIT, IllegalInstruction
from rv32.disasm import disassemble
from rv32.memory import Memory
from rv32.pipeline import PipelineConfig, simulate, sources_and_dest
from rv32.timing import CycleModel, InstrClass, classify

FENCE_IORW = 0x0FF0000F
FENCE_TSO = 0x8330000F  # fm = 1000, pred = rw, succ = rw


def cpu_from_words(words, **kwargs):
    cpu = CPU(Memory(4096), **kwargs)
    for n, w in enumerate(words):
        cpu.memory.store(4 * n, 4, w)
    return cpu


@pytest.mark.parametrize("word", [
    FENCE_IORW,
    FENCE_TSO,
    0x0000000F,                 # empty pred/succ
    FENCE_IORW | (5 << 7),      # reserved rd is ignored
    FENCE_IORW | (7 << 15),     # reserved rs1 is ignored
    0xFFF0000F,                 # every fm/pred/succ bit set
])
def test_fence_changes_nothing_but_pc(word):
    cpu = cpu_from_words([word])
    for r in range(1, 32):
        cpu.regs.write(r, 0x80000000 + r)
    before = [cpu.regs.read(r) for r in range(32)]
    cpu.step()
    assert cpu.pc == 4
    assert [cpu.regs.read(r) for r in range(32)] == before
    assert not cpu.halted


def test_fence_i_is_not_base_rv32i():
    cpu = cpu_from_words([0x0000100F])
    with pytest.raises(IllegalInstruction):
        cpu.step()
    assert cpu.stats.instructions == 0


@pytest.mark.parametrize("funct3", [2, 3, 4, 5, 6, 7])
def test_reserved_misc_mem_funct3_is_illegal(funct3):
    cpu = cpu_from_words([0x0000000F | (funct3 << 12)])
    with pytest.raises(IllegalInstruction):
        cpu.step()


def test_fence_is_retired_with_its_own_class_and_cost():
    cpu = cpu_from_words([FENCE_IORW, FENCE_IORW], cycle_model=CycleModel(fence=3))
    cpu.run(max_steps=2)
    assert cpu.stats.by_class[InstrClass.FENCE] == 2
    assert cpu.stats.cycles == 6


def test_classify_misc_mem():
    assert classify(0x0F) is InstrClass.FENCE


def test_fence_between_a_store_and_a_load_keeps_memory_semantics():
    cpu = cpu_from_words([
        e.i("addi", 1, 0, 123),
        e.store("sw", 1, 0, 1024),
        FENCE_IORW,
        e.load("lw", 2, 0, 1024),
    ])
    cpu.run(max_steps=4)
    assert cpu.regs.read(2) == 123


def test_disassembles_as_fence():
    assert disassemble(FENCE_IORW) == "fence"
    assert disassemble(0x0000000F) == "fence"


def test_fence_i_stays_data_in_disassembly():
    assert disassemble(0x0000100F) == ".word 0x0000100f"


def test_assembler_emits_plain_fence():
    assert assemble("fence").words == [FENCE_IORW]


@pytest.mark.parametrize("text, word", [
    ("fence rw, rw", 0x0330000F),
    ("fence w, r", 0x0120000F),
    ("fence iorw, iorw", FENCE_IORW),
    ("fence r, rw", 0x0230000F),
    ("fence ow, i", 0x0580000F),
    ("fence RW,W", 0x0310000F),
    ("fence.tso", 0x8330000F),
])
def test_assembler_encodes_fence_sets(text, word):
    assert assemble(text).words == [word]


@pytest.mark.parametrize("text", [
    "fence rw", "fence rw, rw, rw", "fence x, r", "fence r, 1", "fence r, buf+1",
    "fence.tso rw, rw",
])
def test_assembler_rejects_bad_fence_operands(text):
    from rv32.asm_parse import AsmError
    with pytest.raises(AsmError):
        assemble(text)


@pytest.mark.parametrize("text", [
    "fence rw, rw", "fence w, r", "fence r, rw", "fence ow, i", "fence.tso",
])
def test_fence_sets_round_trip_through_disassembly(text):
    word = assemble(text).words[0]
    assert disassemble(word) == text


def test_fence_with_sets_executes_as_a_no_op():
    program = assemble("""
        li a0, 7
        fence w, r
        fence.tso
        fence rw, rw
        addi a0, a0, 1
        li a7, 93
        ecall
    """)
    cpu = CPU(Memory(4096))
    cpu.memory.load_bytes(0, program.to_bytes())
    cpu.run(max_steps=20)
    assert cpu.halted and cpu.exit_code == 8
def test_assembled_fence_runs_and_exits():
    program = assemble("""
        li a0, 5
        fence
        li a7, 93
        ecall
    """)
    cpu = CPU(Memory(4096))
    cpu.memory.load_bytes(0, program.to_bytes())
    cpu.run(max_steps=10)
    assert cpu.halted and cpu.exit_code == 5


def test_fence_has_no_register_dependencies_in_the_pipeline():
    assert sources_and_dest(FENCE_IORW | (5 << 7) | (7 << 15)) == ((), None)


def test_fence_does_not_stall_after_a_load():
    # The word's reserved rs1 field names the load's destination, but FENCE
    # reads no registers, so no load-use stall may appear.
    program = [
        e.load("lw", 5, 0, 1024),
        FENCE_IORW | (5 << 15),
        e.i("addi", 17, 0, SYS_EXIT),
        e.ECALL,
    ]
    result = simulate(cpu_from_words(program), PipelineConfig())
    assert result.data_stall_cycles == 0
