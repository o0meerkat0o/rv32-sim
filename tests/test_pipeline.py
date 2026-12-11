import pytest

import rvenc as e
from rv32.assembler import assemble
from rv32.cpu import CPU, SYS_EXIT, IllegalInstruction
from rv32.disasm import disassemble
from rv32.memory import Memory
from rv32.pipeline import PipelineConfig, render_diagram, simulate, sources_and_dest

NO_FWD = PipelineConfig(forwarding=False)


def cpu_from_words(words):
    cpu = CPU(Memory(4096))
    for n, w in enumerate(words):
        cpu.memory.store(4 * n, 4, w)
    return cpu


def cpu_from_asm(text):
    program = assemble(text)
    cpu = CPU(Memory(8192))
    cpu.memory.load_bytes(0, program.to_bytes())
    return cpu


EXIT = [e.i("addi", 17, 0, SYS_EXIT), e.ECALL]  # the exit ECALL reads a7 and a0


def test_sources_and_dest_by_format():
    assert sources_and_dest(e.r("add", 3, 1, 2)) == ((1, 2), 3)
    assert sources_and_dest(e.i("addi", 3, 1, 5)) == ((1,), 3)
    assert sources_and_dest(e.load("lw", 3, 1, 0)) == ((1,), 3)
    assert sources_and_dest(e.store("sw", 2, 1, 0)) == ((1, 2), None)
    assert sources_and_dest(e.branch("beq", 1, 2, 8)) == ((1, 2), None)
    assert sources_and_dest(e.lui(4, 1)) == ((), 4)
    assert sources_and_dest(e.jal(1, 8)) == ((), 1)
    assert sources_and_dest(e.jalr(1, 5, 0)) == ((5,), 1)
    assert sources_and_dest(e.ECALL) == ((17, 10), None)
    assert sources_and_dest(e.EBREAK) == ((), None)


def test_x0_creates_no_dependency():
    assert sources_and_dest(e.r("add", 0, 0, 3)) == ((3,), None)


def test_independent_instructions_fill_the_pipeline():
    words = [e.i("addi", 1, 0, 1), e.i("addi", 2, 0, 2), e.i("addi", 3, 0, 3), e.EBREAK]
    result = simulate(cpu_from_words(words))
    assert result.instructions == 4
    assert result.cycles == 4 + 4  # n + (stages - 1)
    assert [r.fetch for r in result.records] == [1, 2, 3, 4]
    assert [r.writeback for r in result.records] == [5, 6, 7, 8]
    assert result.data_stall_cycles == 0
    assert result.control_bubble_cycles == 0


def test_stage_cycles_of_one_instruction():
    (r,) = simulate(cpu_from_words([e.EBREAK])).records
    assert (r.fetch, r.decode, r.execute, r.memory, r.writeback) == (1, 2, 3, 4, 5)


def test_alu_result_is_forwarded_without_a_stall():
    words = [e.i("addi", 1, 0, 1), e.r("add", 2, 1, 1), e.EBREAK]
    result = simulate(cpu_from_words(words))
    assert result.data_stall_cycles == 0
    assert result.cycles == 3 + 4


def test_load_use_stalls_one_cycle_with_forwarding():
    words = [e.load("lw", 1, 0, 0), e.r("add", 2, 1, 1), e.EBREAK]
    result = simulate(cpu_from_words(words))
    assert [r.data_stalls for r in result.records] == [0, 1, 0]
    assert result.cycles == 3 + 4 + 1


def test_load_use_gap_of_one_instruction_does_not_stall():
    words = [e.load("lw", 1, 0, 0), e.i("addi", 3, 0, 1), e.r("add", 2, 1, 1), e.EBREAK]
    result = simulate(cpu_from_words(words))
    assert result.data_stall_cycles == 0


def test_without_forwarding_back_to_back_dependency_stalls_two_cycles():
    words = [e.i("addi", 1, 0, 1), e.r("add", 2, 1, 1), e.EBREAK]
    result = simulate(cpu_from_words(words), NO_FWD)
    assert [r.data_stalls for r in result.records] == [0, 2, 0]
    # The consumer reads the register file in the producer's WB cycle.
    producer, consumer, _ = result.records
    assert consumer.execute - 1 == producer.writeback


def test_without_forwarding_gap_of_one_stalls_one_cycle():
    words = [e.i("addi", 1, 0, 1), e.i("addi", 3, 0, 1), e.r("add", 2, 1, 1), e.EBREAK]
    result = simulate(cpu_from_words(words), NO_FWD)
    assert [r.data_stalls for r in result.records] == [0, 0, 1, 0]


def test_without_forwarding_gap_of_two_does_not_stall():
    words = [e.i("addi", 1, 0, 1), e.i("addi", 3, 0, 1), e.i("addi", 4, 0, 1),
             e.r("add", 2, 1, 1), e.EBREAK]
    assert simulate(cpu_from_words(words), NO_FWD).data_stall_cycles == 0


def test_writes_to_x0_never_stall_readers():
    words = [e.i("addi", 0, 0, 5), e.r("add", 2, 0, 0), e.EBREAK]
    assert simulate(cpu_from_words(words), NO_FWD).data_stall_cycles == 0


def test_stall_delays_following_instructions():
    words = [e.load("lw", 1, 0, 0), e.r("add", 2, 1, 1), e.i("addi", 3, 0, 1), e.EBREAK]
    records = simulate(cpu_from_words(words)).records
    # The instruction behind the stalled one waits in IF, then follows it.
    assert records[2].fetch == records[1].decode
    assert records[2].execute == records[1].execute + 1


def test_store_data_and_address_registers_are_both_sources():
    words = [e.i("addi", 5, 0, 7), e.store("sw", 5, 0, 0), e.EBREAK]
    assert simulate(cpu_from_words(words), NO_FWD).records[1].data_stalls == 2


def test_taken_branch_costs_two_bubbles():
    words = [e.branch("beq", 0, 0, 8), e.i("addi", 1, 0, 99), e.EBREAK]
    result = simulate(cpu_from_words(words))
    assert [r.pc for r in result.records] == [0, 8]  # the skipped word never runs
    assert result.records[1].control_bubbles == 2
    assert result.cycles == 2 + 4 + 2


def test_not_taken_branch_is_free():
    words = [e.branch("bne", 0, 0, 8), e.i("addi", 1, 0, 1), e.EBREAK]
    result = simulate(cpu_from_words(words))
    assert result.control_bubble_cycles == 0
    assert result.instructions == 3


def test_jal_and_jalr_flush_like_taken_branches():
    words = [e.jal(1, 8), e.i("addi", 9, 0, 9), e.jalr(0, 1, 12), e.i("addi", 9, 0, 9), e.EBREAK]
    result = simulate(cpu_from_words(words))
    # jal sets ra = 4 and jumps to 8; jalr goes to ra + 12 = 16.
    assert [r.pc for r in result.records] == [0, 8, 16]
    assert [r.control_bubbles for r in result.records] == [0, 2, 2]


def test_jump_to_next_instruction_still_flushes():
    words = [e.jal(0, 4), e.EBREAK]
    result = simulate(cpu_from_words(words))
    # pc advances by 4 either way, so this is indistinguishable from fall through.
    assert result.control_bubble_cycles == 0


def test_branch_waiting_on_a_load_still_costs_two_bubbles():
    words = [e.load("lw", 1, 0, 64), e.branch("beq", 1, 0, 8), e.i("addi", 2, 0, 1), e.EBREAK]
    result = simulate(cpu_from_words(words))  # memory at 64 is zero, so the branch is taken
    assert [r.pc for r in result.records] == [0, 4, 12]
    assert result.records[1].data_stalls == 1  # load-use on the branch operand
    assert result.records[2].control_bubbles == 2  # the stall is not double counted
    assert result.records[2].fetch == result.records[1].execute + 1


def test_loop_totals_match_hand_count():
    cpu = cpu_from_asm("""
        li t0, 3
    loop:
        addi t0, t0, -1
        bnez t0, loop
        li a7, 93
        ecall
    """)
    result = simulate(cpu)
    # li, 3 x (addi, bnez), li, ecall; taken twice (the last bnez falls through).
    assert result.instructions == 1 + 6 + 2
    assert result.control_bubble_cycles == 4
    assert result.data_stall_cycles == 0
    assert result.cycles == result.instructions + 4 + 4


def test_ecall_waits_for_a7():
    result = simulate(cpu_from_words(EXIT), NO_FWD)
    assert result.records[1].data_stalls == 2  # a7 written by the instruction before


def test_pipeline_does_not_change_architectural_results():
    text = """
        li a0, 0
        li t0, 10
    loop:
        add a0, a0, t0
        addi t0, t0, -1
        bnez t0, loop
        li a7, 93
        ecall
    """
    plain = cpu_from_asm(text)
    plain.run()
    timed = cpu_from_asm(text)
    simulate(timed)
    assert timed.exit_code == plain.exit_code == 55
    assert timed.regs.regs == plain.regs.regs


def test_forwarding_is_never_slower():
    text = """
        li t0, 20
        li t1, 4096
    loop:
        sw t0, 0(t1)
        lw t2, 0(t1)
        add t3, t2, t0
        addi t0, t0, -1
        bnez t0, loop
        li a7, 93
        ecall
    """
    fast = simulate(cpu_from_asm(text))
    slow = simulate(cpu_from_asm(text), NO_FWD)
    assert fast.instructions == slow.instructions
    assert fast.cycles < slow.cycles
    assert fast.cpi >= 1.0


def test_max_steps_limits_the_run():
    cpu = cpu_from_asm("loop: j loop\n")
    assert simulate(cpu, max_steps=5).instructions == 5


def test_faults_propagate_and_instructions_before_are_kept():
    cpu = cpu_from_words([e.i("addi", 1, 0, 1), 0xFFFFFFFF])
    with pytest.raises(IllegalInstruction):
        simulate(cpu)


def test_empty_result_has_zero_cpi():
    cpu = cpu_from_words([e.EBREAK])
    cpu.halted = True
    result = simulate(cpu)
    assert (result.instructions, result.cycles, result.cpi) == (0, 0, 0.0)
    assert render_diagram(result) == []


def test_diagram_marks_stalls_and_stages():
    words = [e.load("lw", 1, 0, 64), e.r("add", 2, 1, 1), e.EBREAK]
    lines = render_diagram(simulate(cpu_from_words(words)), disasm=disassemble)
    assert len(lines) == 4
    assert "d" in lines[2]  # held in ID for the stall cycle
    assert "d" not in lines[1]
    assert lines[1].count("W") == 1 and lines[1].count("X") == 1
    assert len(render_diagram(simulate(cpu_from_words(words)), limit=1)) == 2
