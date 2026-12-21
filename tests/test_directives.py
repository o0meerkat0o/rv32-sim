import pytest

from rv32.asm_parse import AsmError
from rv32.assembler import assemble
from rv32.cpu import CPU
from rv32.memory import Memory


def data_of(src: str) -> bytes:
    return assemble(src).data


def test_word_half_byte_are_little_endian():
    src = """
    .data
    .word 0x11223344
    .half 0xBEEF
    .byte 1, 2
    """
    assert data_of(src) == bytes.fromhex("44332211 EFBE 0102")


def test_negative_values_wrap_to_twos_complement():
    src = ".data\n.byte -1, -128\n.half -2\n.word -1, -2147483648"
    assert data_of(src) == bytes.fromhex("FF80 FEFF FFFFFFFF 00000080")


@pytest.mark.parametrize("src", [
    ".data\n.byte 256", ".data\n.byte -129",
    ".data\n.half 65536", ".data\n.half -32769",
    ".data\n.word 4294967296", ".data\n.word -2147483649",
])
def test_out_of_range_values_are_rejected(src):
    with pytest.raises(AsmError):
        assemble(src)


def test_range_boundaries_accepted():
    assert data_of(".data\n.byte 255\n.half 65535\n.word 4294967295") == b"\xff" * 7


def test_strings_and_nul_terminators():
    src = '.data\n.ascii "ab"\n.asciz "cd"\n.string "e\\n"'
    assert data_of(src) == b"abcd\x00e\n\x00"


def test_multiple_string_operands():
    assert data_of('.data\n.asciz "a", "b"') == b"a\x00b\x00"


def test_space_and_zero_fill_with_zeros():
    assert data_of(".data\n.byte 9\n.space 3\n.zero 2\n.byte 7") == b"\x09" + bytes(5) + b"\x07"


def test_align_pads_to_power_of_two():
    prog = assemble(".data\n.byte 1\n.align 2\nx: .byte 2\n.align 3\ny: .byte 3")
    assert prog.data == b"\x01\x00\x00\x00\x02" + bytes(3) + b"\x03"
    assert prog.symbols["x"] % 4 == 0
    assert prog.symbols["y"] % 8 == 0


def test_align_already_aligned_adds_nothing():
    assert data_of(".data\n.word 1\n.align 2\n.byte 5") == b"\x01\x00\x00\x00\x05"


def test_data_follows_text_word_aligned():
    prog = assemble("addi x1, x0, 1\nebreak\n.data\nv: .word 7", base=0x100)
    assert prog.data_base == 0x108
    assert prog.symbols["v"] == 0x108


def test_large_align_moves_data_base():
    prog = assemble("nop\n.data\n.align 4\nv: .byte 1", base=0)
    assert prog.data_base == 16 and prog.symbols["v"] == 16


def test_labels_resolve_across_sections():
    src = """
    .text
    start: la a0, table
           lw a1, 4(a0)
           ebreak
    .data
    table: .word 10, 20, 30
    end:
    """
    prog = assemble(src)
    assert prog.symbols["start"] == 0
    assert prog.symbols["table"] == prog.data_base == 16  # la is two words
    assert prog.symbols["end"] == prog.data_base + 12


def test_word_can_hold_label_addresses():
    src = """
    .text
    f: nop
    .data
    ptr: .word f, ptr
    """
    prog = assemble(src, base=0x40)
    f, ptr = prog.symbols["f"], prog.symbols["ptr"]
    assert prog.data == f.to_bytes(4, "little") + ptr.to_bytes(4, "little")


def test_sections_can_interleave():
    src = """
    .text
    nop
    .data
    a: .byte 1
    .text
    nop
    .data
    b: .byte 2
    """
    prog = assemble(src)
    assert len(prog.words) == 2
    assert prog.data == b"\x01\x02"
    assert prog.symbols["b"] == prog.symbols["a"] + 1


def test_to_bytes_pads_between_text_and_data():
    prog = assemble("nop\n.data\n.align 3\n.byte 0xAA", base=0)
    image = prog.to_bytes()
    assert image[:4] == prog.text_bytes()
    assert image[4:8] == bytes(4)
    assert image[8] == 0xAA and len(image) == 9


def test_to_bytes_without_data_is_just_text():
    prog = assemble("nop")
    assert prog.to_bytes() == prog.text_bytes()


def test_globl_is_ignored():
    prog = assemble(".globl main\n.global main\nmain: nop")
    assert len(prog.words) == 1
    assert prog.symbols["main"] == 0


def test_label_on_section_directive_binds_to_previous_section():
    prog = assemble("nop\nhere: .data\nthere: .byte 1")
    assert prog.symbols["here"] == 4
    assert prog.symbols["there"] == prog.data_base


def test_duplicate_label_across_sections():
    with pytest.raises(AsmError) as exc:
        assemble("x: nop\n.data\nx: .byte 1")
    assert exc.value.line == 3


@pytest.mark.parametrize("src", [
    ".word 5",                      # data directive in .text
    ".text\n.asciz \"x\"",
    ".data\nnop",                   # instruction in .data
    ".data\n.word",                 # missing values
    ".data\n.asciz 5",              # wrong operand kind
    ".data\n.ascii",
    ".data\n.space",
    ".data\n.space -1",
    ".data\n.space 1, 2, 3",
    ".data\n.align 13",
    ".data\n.align x",
    ".text 1",
    ".data\n.frob 1",
    ".data\n.word undefined_label",
])
def test_malformed_directives_raise_asm_error(src):
    with pytest.raises(AsmError):
        assemble(src)


def test_error_line_numbers_for_directives():
    with pytest.raises(AsmError) as exc:
        assemble(".data\n.byte 1\n.byte 999")
    assert exc.value.line == 3


def test_text_align_up_to_four_is_noop():
    assert len(assemble(".align 2\nnop").words) == 1
    with pytest.raises(AsmError):
        assemble(".align 3\nnop")


def test_program_reads_its_own_data_on_the_cpu():
    src = """
    .text
        la   a0, vals
        lw   t0, 0(a0)
        lh   t1, 4(a0)
        lbu  t2, 6(a0)
        lb   t3, 7(a0)
        li   a7, 93
        li   a0, 0
        ecall
    .data
    vals: .word 0x80000001
          .half -2
          .byte 200, -56
    """
    prog = assemble(src)
    mem = Memory()
    mem.load_bytes(prog.base, prog.to_bytes())
    cpu = CPU(mem)
    cpu.run(max_steps=100)
    assert cpu.halted and cpu.exit_code == 0
    assert cpu.regs.read(5) == 0x80000001
    assert cpu.regs.read(6) == 0xFFFFFFFE
    assert cpu.regs.read(7) == 200
    assert cpu.regs.read(28) == 0xFFFFFFC8


def test_balign_pads_to_byte_boundary():
    prog = assemble(".data\n.byte 1\n.balign 4\nx: .byte 2\n.balign 8\ny: .byte 3")
    assert prog.data == b"\x01\0\0\0\x02\0\0\0\x03"
    assert prog.symbols["x"] - prog.data_base == 4
    assert prog.symbols["y"] - prog.data_base == 8


def test_balign_one_and_already_aligned_add_nothing():
    assert data_of(".data\n.byte 1\n.balign 1\n.byte 2") == b"\x01\x02"
    assert data_of(".data\n.word 1\n.balign 4\n.byte 5") == b"\x01\0\0\0\x05"


def test_p2align_matches_align():
    src = ".data\n.byte 1\n{} 3\nx: .byte 2"
    assert data_of(src.format(".p2align")) == data_of(src.format(".align"))


def test_balign_moves_data_base():
    prog = assemble("nop\n.data\n.balign 16\nv: .byte 1", base=0)
    assert prog.data_base == 16


def test_balign_in_text_up_to_four_is_noop():
    assert len(assemble(".balign 4\nnop").words) == 1
    assert len(assemble(".p2align 2\nnop").words) == 1
    with pytest.raises(AsmError):
        assemble(".balign 8\nnop")


@pytest.mark.parametrize("src", [
    ".data\n.balign 3",       # not a power of two
    ".data\n.balign 0",
    ".data\n.balign 8192",    # beyond the supported maximum
    ".data\n.balign",
    ".data\n.p2align 13",
    ".data\n.balign -4",
])
def test_bad_alignment_operands(src):
    with pytest.raises(AsmError):
        assemble(src)


def test_gnu_integer_directive_aliases():
    src = ".data\n.short 0x1234\n.2byte -1\n.long 0xAABBCCDD\n.4byte 1"
    assert data_of(src) == bytes.fromhex("3412 FFFF DDCCBBAA 01000000")


@pytest.mark.parametrize("src", [".data\n.short 65536", ".data\n.long -2147483649",
                                 ".data\n.2byte -32769", ".data\n.4byte 4294967296"])
def test_alias_range_checks_match_originals(src):
    with pytest.raises(AsmError):
        assemble(src)


def test_skip_is_space():
    assert data_of(".data\n.skip 3\n.byte 9") == b"\0\0\0\x09"


def test_space_fill_value():
    assert data_of(".data\n.space 3, 0xAB\n.skip 2, -1") == b"\xab\xab\xab\xff\xff"


def test_space_fill_does_not_move_labels_wrongly():
    prog = assemble(".data\na: .space 5, 7\nb: .byte 1")
    assert prog.symbols["b"] - prog.symbols["a"] == 5
    assert prog.data == bytes([7] * 5) + b"\x01"


@pytest.mark.parametrize("src", [".data\n.space 2, 256", ".data\n.space 2, -129",
                                 ".data\n.zero 2, 1", ".data\n.space 1, 2, 3"])
def test_bad_space_fill(src):
    with pytest.raises(AsmError):
        assemble(src)
