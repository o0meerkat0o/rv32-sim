import pytest

from rv32.asm_parse import (
    AsmError, Immediate, MemRef, Register, Reloc, StringLiteral, Symbol,
    parse_line, parse_operand, parse_source, split_operands, strip_comment,
)


def test_register_names_abi_and_numeric():
    assert parse_operand("x0") == Register(0)
    assert parse_operand("x31") == Register(31)
    assert parse_operand("zero") == Register(0)
    assert parse_operand("ra") == Register(1)
    assert parse_operand("sp") == Register(2)
    assert parse_operand("fp") == Register(8)
    assert parse_operand("s0") == Register(8)
    assert parse_operand("a7") == Register(17)
    assert parse_operand("t6") == Register(31)
    assert parse_operand("A0") == Register(10)


def test_register_out_of_range_is_a_symbol_not_a_register():
    assert parse_operand("x32") == Symbol("x32")


@pytest.mark.parametrize("text,value", [
    ("0", 0), ("42", 42), ("-1", -1), ("+7", 7),
    ("0x10", 16), ("0XfF", 255), ("-0x80", -128),
    ("0b101", 5), ("0o17", 15), ("1_000", 1000),
    ("0xFFFF_FFFF", 0xFFFFFFFF), ("-2147483648", -2147483648),
])
def test_integers(text, value):
    assert parse_operand(text) == Immediate(value)


def test_character_literals():
    assert parse_operand("'a'") == Immediate(97)
    assert parse_operand("'\\n'") == Immediate(10)
    assert parse_operand("'\\0'") == Immediate(0)
    with pytest.raises(AsmError):
        parse_operand("'ab'")


def test_string_literal_escapes():
    assert parse_operand('"hi\\n"') == StringLiteral(b"hi\n")
    assert parse_operand('"a\\x41\\"b"') == StringLiteral(b'aA"b')
    assert parse_operand('""') == StringLiteral(b"")
    with pytest.raises(AsmError):
        parse_operand('"oops')
    with pytest.raises(AsmError):
        parse_operand('"\\q"')
    with pytest.raises(AsmError):
        parse_operand('"\\x4"')


def test_symbols():
    assert parse_operand("loop") == Symbol("loop")
    assert parse_operand(".L1") == Symbol(".L1")
    assert parse_operand("_start") == Symbol("_start")


def test_memory_operands():
    assert parse_operand("8(sp)") == MemRef(Immediate(8), Register(2))
    assert parse_operand("-4(x5)") == MemRef(Immediate(-4), Register(5))
    assert parse_operand("(a0)") == MemRef(Immediate(0), Register(10))
    assert parse_operand("0( a1 )") == MemRef(Immediate(0), Register(11))
    assert parse_operand("table(t0)") == MemRef(Symbol("table"), Register(5))
    assert parse_operand("%lo(buf)(a0)") == MemRef(
        Reloc("lo", Symbol("buf")), Register(10))
    with pytest.raises(AsmError):
        parse_operand("4(8)")


def test_reloc_operands():
    assert parse_operand("%hi(msg)") == Reloc("hi", Symbol("msg"))
    assert parse_operand("%lo(0x1234)") == Reloc("lo", Immediate(0x1234))
    with pytest.raises(AsmError):
        parse_operand("%hi(a0)")


def test_bad_operands():
    for bad in ["", "1 2", "@x", "3abc"]:
        with pytest.raises(AsmError):
            parse_operand(bad)


def test_strip_comment_respects_quotes():
    assert strip_comment("addi x1, x0, 1 # note") == "addi x1, x0, 1 "
    assert strip_comment("nop ; note") == "nop "
    assert strip_comment('.asciz "a#b;c" # real') == '.asciz "a#b;c" '
    assert strip_comment(r".asciz \"x\" ") == r".asciz \"x\" "
    assert strip_comment(r""".byte '#'""") == r""".byte '#'"""
    assert strip_comment('.asciz "q\\"#" # c') == '.asciz "q\\"#" '


def test_split_operands():
    assert split_operands("") == []
    assert split_operands("a0, 4(sp)") == ["a0", "4(sp)"]
    assert split_operands('"a,b", 3') == ['"a,b"', "3"]
    assert split_operands("',', 1") == ["','", "1"]
    assert split_operands("%lo(x)(a0)") == ["%lo(x)(a0)"]
    for bad in ["a,,b", "a,", ",a", "(a", "a)", '"x']:
        with pytest.raises(AsmError):
            split_operands(bad)


def test_parse_line_instruction():
    stmt = parse_line("  ADDI a0, a0, -1   # decrement", 7)
    assert stmt.line == 7
    assert stmt.labels == []
    assert stmt.op == "addi"
    assert stmt.operands == [Register(10), Register(10), Immediate(-1)]


def test_parse_line_labels():
    stmt = parse_line("loop: bnez a0, loop")
    assert stmt.labels == ["loop"]
    assert stmt.op == "bnez"
    assert stmt.operands == [Register(10), Symbol("loop")]
    stmt = parse_line("a: b: nop")
    assert stmt.labels == ["a", "b"]
    assert stmt.op == "nop"
    stmt = parse_line("end:")
    assert stmt.labels == ["end"] and stmt.op is None and stmt.operands == []
    assert parse_line("   x1:  # just a label").labels == ["x1"]


def test_parse_line_blank_and_comment_only():
    assert parse_line("") is None
    assert parse_line("    ") is None
    assert parse_line("# nothing") is None
    assert parse_line("   ; nothing") is None


def test_parse_line_directives():
    stmt = parse_line('msg: .asciz "hi, there"')
    assert stmt.labels == ["msg"]
    assert stmt.op == ".asciz"
    assert stmt.operands == [StringLiteral(b"hi, there")]
    stmt = parse_line(".word 1, 0xFFFFFFFF, label")
    assert stmt.operands == [Immediate(1), Immediate(0xFFFFFFFF), Symbol("label")]
    assert parse_line(".text").operands == []


def test_parse_line_errors_carry_line_number():
    with pytest.raises(AsmError) as info:
        parse_line("addi a0, a0,", 12)
    assert info.value.line == 12
    assert "line 12" in str(info.value)
    with pytest.raises(AsmError):
        parse_line("123 abc", 1)


def test_parse_source_tracks_line_numbers():
    src = "\n".join([
        "# header",
        ".text",
        "",
        "start:",
        "  li a0, 5",
        "  ecall  # done",
    ])
    stmts = parse_source(src)
    assert [(s.line, s.op) for s in stmts] == [
        (2, ".text"), (4, None), (5, "li"), (6, "ecall")]
    assert stmts[1].labels == ["start"]


def test_parse_source_reports_the_failing_line():
    with pytest.raises(AsmError) as info:
        parse_source("nop\nnop\naddi a0, ,1\n")
    assert info.value.line == 3
