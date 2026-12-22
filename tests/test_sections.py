import pytest

from rv32.asm_parse import AsmError
from rv32.assembler import assemble


def test_section_text_and_data_names():
    prog = assemble("""
    .section .text
    start: addi a0, zero, 1
    .section .data
    val: .word 7
    """)
    assert len(prog.words) == 1
    assert prog.data == (7).to_bytes(4, "little")
    assert prog.symbols["val"] == prog.data_base


@pytest.mark.parametrize("name", [".rodata", ".rodata.str1.4", ".bss", ".sdata", ".srodata.cst4"])
def test_data_like_sections_go_to_data(name):
    prog = assemble(f".section {name}\n.byte 5\n.text\nnop")
    assert prog.data == b"\x05" and len(prog.words) == 1


@pytest.mark.parametrize("name", [".text.init", ".init"])
def test_text_like_sections_hold_code(name):
    assert len(assemble(f".section {name}\nnop").words) == 1


def test_section_flags_and_type_are_ignored():
    prog = assemble("""
    .section .text.init,"ax",@progbits
    .globl main
    .type main, @function
    main: nop
    .size main, .-main
    .section .rodata, "a", @progbits
    msg: .asciz "hi"
    """)
    assert prog.data == b"hi\x00"
    assert prog.symbols["main"] == 0


def test_rodata_and_bss_shorthands():
    prog = assemble(".rodata\n.half 1\n.bss\n.half 2\n.text\nnop")
    assert prog.data == b"\x01\x00\x02\x00"


def test_metadata_directives_ignored():
    prog = assemble('.file "a.c"\n.option norvc\n.attribute arch, "rv32i2p1"\n'
                    '.ident "x"\n.local foo\n.weak bar\nnop')
    assert len(prog.words) == 1


def test_instructions_rejected_in_rodata_section():
    with pytest.raises(AsmError):
        assemble(".section .rodata\nnop")


def test_unknown_section_and_missing_name_rejected():
    with pytest.raises(AsmError, match="unsupported section"):
        assemble(".section .weird\nnop")
    with pytest.raises(AsmError, match="section name"):
        assemble(".section")


def test_rodata_takes_no_operands():
    with pytest.raises(AsmError):
        assemble(".rodata 1")
