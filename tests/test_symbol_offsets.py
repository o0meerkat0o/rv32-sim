import struct

import pytest

from rv32.asm_parse import AsmError, Symbol, parse_source
from rv32.assembler import assemble


def test_symbol_offset_is_parsed_with_signed_addend():
    stmts = parse_source("la a0, buf+4\nla a1, buf - 8")
    assert stmts[0].operands[1] == Symbol("buf", 4)
    assert stmts[1].operands[1] == Symbol("buf", -8)


def test_data_word_with_label_offset():
    prog = assemble("""
        .data
    buf: .word 1, 2, 3
    ptr: .word buf+4, buf-4, buf+0
    """)
    base = prog.data_base
    words = struct.unpack("<6I", prog.data)
    assert words[3] == base + 4
    assert words[4] == (base - 4) & 0xFFFFFFFF      # wraps to 32 bits
    assert words[5] == base


def test_la_with_offset_matches_la_of_shifted_label():
    plain = assemble("la a0, buf\n.data\n.word 0\nbuf: .word 0")
    shifted = assemble("la a0, buf+12\n.data\n.word 0\nbuf: .word 0")
    # Same auipc, different low part: addresses differ by exactly 12.
    assert shifted.words[0] == plain.words[0]
    assert ((shifted.words[1] >> 20) - (plain.words[1] >> 20)) & 0xFFF == 12


def test_la_offset_crossing_a_hi_boundary():
    # 0x7FC + 8 carries into %hi; the pair must still rebuild the address.
    src = "la a0, buf+2048\n.data\nbuf: .word 0"
    prog = assemble(src)
    auipc, addi = prog.words
    hi = auipc & 0xFFFFF000
    lo = addi >> 20
    lo = lo - 4096 if lo & 0x800 else lo
    assert (0 + hi + lo) & 0xFFFFFFFF == prog.symbols["buf"] + 2048


def test_offset_in_memory_operand_and_constants():
    prog = assemble("""
        .equ N, 3
        lw a0, buf+N*4(zero)
        .data
    buf: .word 0
    """)
    expected = assemble("lw a0, %d(zero)\n.data\nbuf: .word 0" %
                        (prog.symbols["buf"] + 12))
    assert prog.words == expected.words


def test_branch_target_with_offset():
    prog = assemble("""
    top: nop
         nop
         beq zero, zero, top+4
    """)
    assert prog.words[2] == assemble("nop\nnop\nbeq zero, zero, -4").words[2]


def test_unknown_label_with_offset_is_an_error():
    with pytest.raises(AsmError, match="undefined label"):
        assemble("la a0, nowhere+4")


def test_equ_constant_plus_number_is_still_a_number():
    prog = assemble(".equ BASE, 0x100\nli a0, BASE+4")
    assert prog.words == assemble("li a0, 0x104").words


def test_offset_must_be_constant():
    with pytest.raises(AsmError):
        assemble("la a0, buf+other\n.data\nbuf: .word 0\nother: .word 0")


def test_constant_before_label_is_parsed():
    stmts = parse_source(".equ N, 3\nla a0, 4+buf\nla a1, (2*8) + buf\nla a2, N*4+buf")
    ops = [st.operands[1] for st in stmts if getattr(st, "operands", None)]
    assert ops == [Symbol("buf", 4), Symbol("buf", 16), Symbol("buf", 12)]


def test_constant_before_label_matches_label_first_form():
    a = assemble("la a0, 12+buf\n.data\nbuf: .word 0")
    b = assemble("la a0, buf+12\n.data\nbuf: .word 0")
    assert a.words == b.words


def test_data_word_constant_before_label():
    prog = assemble(".data\nbuf: .word 0\nptr: .word 8+buf, -4+buf")
    words = struct.unpack("<3I", prog.data)
    assert words[1] == prog.data_base + 8
    assert words[2] == (prog.data_base - 4) & 0xFFFFFFFF


def test_constant_before_label_rejects_lower_precedence_operator():
    # 1<<2+buf would mean 1<<(2+buf), which is not an offset.
    with pytest.raises(AsmError):
        assemble("la a0, 1<<2+buf\n.data\nbuf: .word 0")


def test_label_minus_form_still_works_and_label_minus_label_rejected():
    stmts = parse_source("la a0, buf-8")
    assert stmts[0].operands[1] == Symbol("buf", -8)
    with pytest.raises(AsmError):
        assemble("la a0, 4-buf\n.data\nbuf: .word 0")
