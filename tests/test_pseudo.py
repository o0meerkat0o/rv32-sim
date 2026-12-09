import pytest

import rvenc as e
from rv32.asm_parse import AsmError
from rv32.assembler import assemble
from rv32.cpu import CPU
from rv32.memory import Memory


def words(src, base=0):
    return assemble(src, base).words


def run(src, steps=200):
    cpu = CPU(Memory(1024))
    for n, word in enumerate(assemble(src).words):
        cpu.memory.store(4 * n, 4, word)
    cpu.run(max_steps=steps)
    return cpu


def test_simple_pseudos():
    assert words("nop") == [e.i("addi", 0, 0, 0)]
    assert words("mv a0, a1") == [e.i("addi", 10, 11, 0)]
    assert words("not t0, t1") == [e.i("xori", 5, 6, -1)]
    assert words("neg t0, t1") == [e.r("sub", 5, 0, 6)]
    assert words("seqz a0, a1") == [e.i("sltiu", 10, 11, 1)]
    assert words("snez a0, a1") == [e.r("sltu", 10, 0, 11)]
    assert words("sltz a0, a1") == [e.r("slt", 10, 11, 0)]
    assert words("sgtz a0, a1") == [e.r("slt", 10, 0, 11)]
    assert words("ret") == [e.jalr(0, 1, 0)]
    assert words("jr t0") == [e.jalr(0, 5, 0)]
    assert words("jalr t0") == [e.jalr(1, 5, 0)]


def test_jumps():
    src = "start: j start\n jal start\n"
    assert words(src) == [e.jal(0, 0), e.jal(1, -4)]


def test_branch_pseudos():
    src = """
    top: beqz a0, top
         bnez a0, top
         bgez a0, top
         bltz a0, top
         blez a0, top
         bgtz a0, top
         bgt a0, a1, top
         ble a0, a1, top
         bgtu a0, a1, top
         bleu a0, a1, top
    """
    assert words(src) == [
        e.branch("beq", 10, 0, 0), e.branch("bne", 10, 0, -4),
        e.branch("bge", 10, 0, -8), e.branch("blt", 10, 0, -12),
        e.branch("bge", 0, 10, -16), e.branch("blt", 0, 10, -20),
        e.branch("blt", 11, 10, -24), e.branch("bge", 11, 10, -28),
        e.branch("bltu", 11, 10, -32), e.branch("bgeu", 11, 10, -36),
    ]


@pytest.mark.parametrize("value, expected", [
    (0, [e.i("addi", 5, 0, 0)]),
    (2047, [e.i("addi", 5, 0, 2047)]),
    (-2048, [e.i("addi", 5, 0, -2048)]),
    (2048, [e.lui(5, 1), e.i("addi", 5, 5, -2048)]),
    (-2049, [e.lui(5, 0xFFFFF), e.i("addi", 5, 5, 2047)]),
    (0x12345000, [e.lui(5, 0x12345)]),  # low half zero: no addi
    (0x12345678, [e.lui(5, 0x12345), e.i("addi", 5, 5, 0x678)]),
    (0x7FFFFFFF, [e.lui(5, 0x80000), e.i("addi", 5, 5, -1)]),
])
def test_li_encodings(value, expected):
    assert words(f"li t0, {value}") == expected


@pytest.mark.parametrize("value", [
    0, 1, -1, 2047, 2048, -2048, -2049, 0x7FFFFFFF, -0x80000000,
    0x80000000, 0xFFFFFFFF, 0xDEADBEEF, 0x800, 0xFFF, 0x1000, 0x7FF,
])
def test_li_loads_exact_32_bit_value(value):
    cpu = run(f"li a0, {value}\n li a7, 93\n ecall")
    assert cpu.regs.read(10) == value & 0xFFFFFFFF


def test_li_negative_and_unsigned_forms_match():
    assert words("li a0, -1") == words("li a0, 0xFFFFFFFF")


def test_li_to_x0_is_harmless():
    cpu = run("li x0, 0x12345678\n li a7, 93\n ecall")
    assert cpu.regs.read(0) == 0


def test_li_rejects_bad_operands():
    for bad in ("li a0, 0x100000000", "li a0, -0x80000001", "li a0, foo",
                "li a0", "li 5, a0"):
        with pytest.raises(AsmError):
            assemble(bad)


def test_li_size_shifts_later_labels():
    prog = assemble("li a0, 0x12345678\nafter: nop\nli a1, 1\nend: nop")
    assert prog.symbols == {"after": 8, "end": 16}


def test_la_is_pc_relative():
    src = "la a0, target\n nop\n target: nop"
    # auipc at 0, target at 12: offset 12 -> hi 0, lo 12
    assert words(src) == [e.auipc(10, 0), e.i("addi", 10, 10, 12), e.i("addi", 0, 0, 0), e.i("addi", 0, 0, 0)]


def test_la_with_negative_low_half_and_base_address():
    # Put the label 0x800 + 4 bytes ahead so lo is negative and hi is bumped.
    src = "la a0, far\n" + "nop\n" * 0x1FE + "far: nop"
    prog = assemble(src, base=0x1000)
    ws = prog.words
    assert prog.symbols["far"] - 0x1000 == 0x800
    assert ws[0] == e.auipc(10, 1)
    assert ws[1] == e.i("addi", 10, 10, -2048)


def test_la_runs_and_computes_absolute_address():
    cpu = CPU(Memory(1024))
    src = "la a0, data\n li a7, 93\n ecall\n nop\n data: nop"
    prog = assemble(src, base=0x100)
    for n, word in enumerate(prog.words):
        cpu.memory.store(0x100 + 4 * n, 4, word)
    cpu.pc = 0x100
    cpu.run(max_steps=20)
    assert cpu.exit_code == prog.symbols["data"]


def test_call_and_ret_round_trip():
    src = """
        li a0, 20
        call double
        li a7, 93
        ecall
    double:
        add a0, a0, a0
        ret
    """
    cpu = run(src)
    assert cpu.halted and cpu.exit_code == 40


def test_call_encoding_and_tail():
    src = "call f\n tail f\n f: nop"
    ws = words(src)
    assert ws[0] == e.auipc(1, 0) and ws[1] == e.jalr(1, 1, 16)
    assert ws[2] == e.auipc(6, 0) and ws[3] == e.jalr(0, 6, 8)


def test_la_and_call_need_labels():
    for bad in ("la a0, 4", "call 8", "tail 8", "la a0", "call"):
        with pytest.raises(AsmError):
            assemble(bad)


def test_undefined_label_in_pseudo_reports_line():
    with pytest.raises(AsmError) as info:
        assemble("nop\n la a0, nowhere")
    assert info.value.line == 2


def test_wrong_operand_counts():
    for bad in ("nop x1", "ret x1", "mv a0", "j", "jr", "beqz a0", "bgt a0, a1"):
        with pytest.raises(AsmError):
            assemble(bad)


def test_labels_on_pseudo_point_at_first_word():
    prog = assemble("a: li t0, 0x12345678\n b: ret")
    assert prog.symbols == {"a": 0, "b": 8}
