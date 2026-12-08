import pytest

import rvenc as e
from rv32.asm_parse import AsmError
from rv32.assembler import assemble
from rv32.cpu import CPU
from rv32.decode import imm_b, imm_j
from rv32.memory import Memory


def words(src, base=0):
    return assemble(src, base).words


def test_matches_reference_encoders():
    src = """
        add x1, x2, x3
        sub a0, a1, a2
        sra t0, t1, t2
        addi x5, x6, -1
        andi s0, s1, 2047
        slli x1, x2, 31
        srai x3, x4, 7
        lw x1, 8(x2)
        lbu x3, -4(sp)
        sh x5, 6(x6)
        sw x7, (x8)
        lui x9, 0xABCDE
        auipc x10, 1
        ecall
        ebreak
    """
    assert words(src) == [
        e.r("add", 1, 2, 3), e.r("sub", 10, 11, 12), e.r("sra", 5, 6, 7),
        e.i("addi", 5, 6, -1), e.i("andi", 8, 9, 2047),
        e.shift_i("slli", 1, 2, 31), e.shift_i("srai", 3, 4, 7),
        e.load("lw", 1, 2, 8), e.load("lbu", 3, 2, -4),
        e.store("sh", 5, 6, 6), e.store("sw", 7, 8, 0),
        e.lui(9, 0xABCDE), e.auipc(10, 1), e.ECALL, e.EBREAK,
    ]


def test_backward_and_forward_branch_labels():
    src = """
    start:  beq x1, x2, end
            addi x1, x1, 1
            bne x1, x2, start
    end:    ebreak
    """
    w = words(src)
    assert w[0] == e.branch("beq", 1, 2, 12)
    assert w[2] == e.branch("bne", 1, 2, -8)
    assert imm_b(w[2]) == -8


def test_jal_label_and_base_address():
    src = """
        jal ra, f
        ebreak
    f:  jalr x0, ra, 0
    """
    w = words(src, base=0x1000)
    assert w[0] == e.jal(1, 8)
    assert imm_j(w[0]) == 8
    assert w[2] == e.jalr(0, 1, 0)


def test_jal_backward_and_branch_numeric_offset():
    w = words("top: addi x0, x0, 0\n jal x0, top\n beq x1, x2, -4")
    assert w[1] == e.jal(0, -4)
    assert w[2] == e.branch("beq", 1, 2, -4)


def test_jalr_memref_form():
    assert words("jalr x1, 12(x5)") == [e.jalr(1, 5, 12)]


def test_symbol_table_includes_trailing_and_stacked_labels():
    prog = assemble("a: b: nop_like: addi x0, x0, 0\nend:", base=0x100)
    assert prog.symbols == {"a": 0x100, "b": 0x100, "nop_like": 0x100, "end": 0x104}
    assert len(prog.words) == 1


def test_hi_lo_split_compensates_for_negative_low_part():
    # 0x12345FFF: low 12 bits are 0xFFF (-1), so hi must round up.
    w = words("lui x1, %hi(0x12345FFF)\naddi x1, x1, %lo(0x12345FFF)")
    cpu = CPU(Memory(64))
    for n, word in enumerate(w):
        cpu.memory.store(4 * n, 4, word)
    cpu.step(); cpu.step()
    assert cpu.regs.read(1) == 0x12345FFF


def test_hi_lo_of_label_and_load_offset():
    src = """
        lui x5, %hi(data)
        lw x6, %lo(data)(x5)
        ebreak
    """
    prog = assemble(src + "\ndata: ebreak", base=0)
    assert prog.symbols["data"] == 12
    assert prog.words[1] == e.load("lw", 6, 5, 12)


def test_assembled_program_runs_a_loop():
    src = """
            addi x1, x0, 5
            addi x2, x0, 0
    loop:   add x2, x2, x1
            addi x1, x1, -1
            bne x1, x0, loop
            addi x17, x0, 93
            addi x10, x2, 0
            ecall
    """
    prog = assemble(src)
    cpu = CPU(Memory(256))
    for n, word in enumerate(prog.words):
        cpu.memory.store(4 * n, 4, word)
    cpu.run(max_steps=100)
    assert cpu.halted and cpu.exit_code == 15


def test_to_bytes_is_little_endian():
    prog = assemble("lui x1, 0x12345")
    assert prog.to_bytes() == e.lui(1, 0x12345).to_bytes(4, "little")


def test_immediate_range_edges():
    assert words("addi x1, x0, 2047") == [e.i("addi", 1, 0, 2047)]
    assert words("addi x1, x0, -2048") == [e.i("addi", 1, 0, -2048)]
    for bad in ("addi x1, x0, 2048", "addi x1, x0, -2049", "lw x1, 2048(x0)", "sw x1, -2049(x0)"):
        with pytest.raises(AsmError):
            assemble(bad)


def test_shift_amount_range():
    assert words("srli x1, x2, 0") == [e.shift_i("srli", 1, 2, 0)]
    for bad in ("slli x1, x2, 32", "slli x1, x2, -1"):
        with pytest.raises(AsmError):
            assemble(bad)


def test_branch_range_and_alignment_limits():
    assert words("beq x0, x0, 4094") == [e.branch("beq", 0, 0, 4094)]
    assert words("beq x0, x0, -4096") == [e.branch("beq", 0, 0, -4096)]
    for bad in ("beq x0, x0, 4096", "beq x0, x0, -4098", "beq x0, x0, 3"):
        with pytest.raises(AsmError):
            assemble(bad)


def test_jal_range_limits():
    assert words("jal x0, 1048574") == [e.jal(0, 1048574)]
    assert words("jal x0, -1048576") == [e.jal(0, -1048576)]
    with pytest.raises(AsmError):
        assemble("jal x0, 1048576")


def test_lui_accepts_signed_and_unsigned_20_bit_values():
    assert words("lui x1, 0xFFFFF") == [e.lui(1, 0xFFFFF)]
    assert words("lui x1, -1") == [e.lui(1, 0xFFFFF)]
    with pytest.raises(AsmError):
        assemble("lui x1, 0x100000")


def test_x0_destination_is_encodable():
    assert words("addi x0, x0, 0") == [0x00000013]


def test_errors_carry_line_numbers():
    with pytest.raises(AsmError) as exc:
        assemble("nop_ok: addi x1, x0, 1\n\n  beq x1, x0, nowhere")
    assert exc.value.line == 3 and "nowhere" in exc.value.message
    with pytest.raises(AsmError) as exc:
        assemble("a: addi x1, x0, 1\na: addi x1, x0, 2")
    assert exc.value.line == 2 and "duplicate" in exc.value.message


@pytest.mark.parametrize("src", [
    "add x1, x2",                # too few operands
    "add x1, x2, 3",             # immediate where register expected
    "addi x1, x2, x3",           # register where immediate expected
    "lw x1, x2",                 # missing memory reference
    "ebreak x1",                 # extra operand
    "frobnicate x1, x2, x3",     # unknown mnemonic
    ".word 5",                   # directives not yet supported
    "jal x1",                    # wrong count
    "beq x1, x2, x3",            # register as target
])
def test_malformed_statements_raise_asm_error(src):
    with pytest.raises(AsmError):
        assemble(src)


def test_base_must_be_aligned():
    with pytest.raises(ValueError):
        assemble("ebreak", base=2)


def test_mnemonics_and_registers_are_case_insensitive():
    assert words("ADD X1, A0, T0") == [e.r("add", 1, 10, 5)]
