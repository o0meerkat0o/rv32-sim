import pytest

from rv32.asm_parse import AsmError, Expr, evaluate_expr, parse_operand
from rv32.assembler import assemble
from rv32.cli import _execute, _load


def ev(text: str, **constants: int) -> int:
    return evaluate_expr(text, constants)


@pytest.mark.parametrize("text, expected", [
    ("1+2*3", 7),
    ("(1+2)*3", 9),
    ("10-3-2", 5),                # left associative
    ("1<<4|1", 17),               # shift binds tighter than |
    ("0xF0 & 0x3C ^ 1", 0x31),    # & binds tighter than ^
    ("1|2^3&4", 3),
    ("-5", -5),
    ("-(-5)", 5),
    ("~0", -1),
    ("~0xFF & 0xFFFF", 0xFF00),
    ("+7", 7),
    ("- - 3", 3),
    ("7/2", 3),
    ("-7/2", -3),                 # truncates towards zero
    ("7/-2", -3),
    ("-7%3", -1),                 # sign follows the dividend
    ("7%-3", 1),
    ("'A'+1", 66),
    ("'\\n'*2", 20),
    ("0b101 + 0o17 + 1_000", 5 + 15 + 1000),
    ("1<<31", 0x80000000),
    ("-1>>1", -1),                # arithmetic shift of a negative value
])
def test_evaluation_and_precedence(text, expected):
    assert ev(text) == expected


def test_constants_are_available():
    assert ev("N*4+OFF", N=3, OFF=1) == 13


@pytest.mark.parametrize("text", [
    "1/0", "5%0", "1<<-1", "1<<65", "(1+2", "1+", "*3", "1 2", "unknown+1",
])
def test_bad_expressions_raise(text):
    with pytest.raises(AsmError):
        ev(text)


def test_parse_operand_produces_expr_only_for_real_expressions():
    assert parse_operand("COUNT*4") == Expr("COUNT*4", 0)
    assert parse_operand("(3<<4)|1") == Expr("(3<<4)|1", 0)
    assert parse_operand("-5").__class__.__name__ == "Immediate"
    assert parse_operand("name").__class__.__name__ == "Symbol"
    with pytest.raises(AsmError):
        parse_operand("4(8)")
    with pytest.raises(AsmError):
        parse_operand("1 2")


def same(a: str, b: str):
    return assemble(a).words == assemble(b).words


def test_expression_in_immediates():
    assert same("addi a0, a0, 3*4+1", "addi a0, a0, 13")
    assert same("andi a0, a0, ~0xF", "andi a0, a0, -16")
    assert same("ori a0, a0, (1<<4)|1", "ori a0, a0, 17")


def test_expression_with_constants_and_chained_equ():
    src = ".equ WORDS, 4\n.equ BYTES, WORDS*4\nli a0, BYTES+1"
    assert same(src, "li a0, 17")


def test_expression_in_memory_offset_and_reloc():
    assert same("lw a0, 4+4(sp)", "lw a0, 8(sp)")
    assert same(".equ N, 3\nsw a0, N*4(s0)", "sw a0, 12(s0)")
    assert same("lw a0, (1+2)*4(sp)", "lw a0, 12(sp)")
    assert same("lui a0, %hi(0x1000+0x234)", "lui a0, %hi(0x1234)")
    assert same("addi a0, a0, %lo(0x1000+0x234)", "addi a0, a0, %lo(0x1234)")


def test_expression_in_data_directives():
    prog = assemble(".data\n.byte 1+1, 'a'-32\n.half 1<<8\n.word 1<<31, -(1<<31)")
    assert prog.data == bytes.fromhex("02 41 0001 00000080 00000080")


def test_li_size_follows_expression_value():
    assert len(assemble("li a0, 0x7FF").words) == 1
    assert len(assemble("li a0, 0x7FF+1").words) == 2
    assert len(assemble("li a0, 0xFFFFF000+0x234").words) == 2
    assert len(assemble("li a0, 1-2").words) == 1


def test_range_checks_apply_to_expression_results():
    with pytest.raises(AsmError):
        assemble("addi a0, a0, 2047+1")
    with pytest.raises(AsmError):
        assemble(".data\n.byte 255+2")
    assemble(".data\n.byte 255+0")
    assemble(".data\n.word 0xFFFFFFFF+0")


def test_expression_errors_carry_the_line():
    with pytest.raises(AsmError) as exc:
        assemble("nop\nnop\nli a0, 1/0")
    assert exc.value.line == 3
    with pytest.raises(AsmError) as exc:
        assemble("nop\nli a0, missing+1")
    assert exc.value.line == 2


def test_constant_must_be_defined_before_use_in_expression():
    with pytest.raises(AsmError):
        assemble("li a0, LATER+1\n.equ LATER, 5")


def test_labels_are_not_constants():
    with pytest.raises(AsmError):
        assemble("start: nop\nli a0, start+4")


def test_expression_program_runs():
    prog = assemble("""
        .equ SHIFT, 4
        .equ MASK, (1<<SHIFT)-1
        li a0, 0x1234
        andi a0, a0, MASK
        li a7, 93
        ecall
    """)
    cpu = _load(prog, 1 << 16)
    _execute(cpu, 1000, None)
    assert cpu.exit_code == 4
