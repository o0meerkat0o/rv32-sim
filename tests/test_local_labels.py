"""Numeric local labels: ``1:`` defined many times, used as ``1f`` / ``1b``."""

import pytest

from rv32.asm_parse import AsmError, Symbol, parse_source
from rv32.assembler import assemble
from rv32.cli import _execute, _load
from rv32.decode import imm_b, imm_j


def imm(word: int, kind: str) -> int:
    return {"b": imm_b, "j": imm_j}[kind](word)


def run_exit_code(source: str) -> int:
    cpu = _load(assemble(source), 1 << 16)
    _execute(cpu, 100_000, None)
    assert cpu.halted and cpu.exit_code is not None
    return cpu.exit_code


def test_backward_and_forward_offsets():
    prog = assemble(
        """
        1:  nop
            beq x0, x0, 1b      # -4
            beq x0, x0, 1f      # +8
            nop
        1:  nop
        """
    )
    assert imm(prog.words[1], 'b') == -4
    assert imm(prog.words[2], 'b') == 8


def test_labels_may_be_reused_and_resolve_to_nearest():
    prog = assemble(
        """
            j 1f            # to the first 1:
        1:  j 1f            # to the second 1:
        1:  j 1b            # back to the second 1:
        """
    )
    assert [imm(w, 'j') for w in prog.words] == [4, 4, 0]


def test_backward_reference_on_same_line_is_itself():
    prog = assemble("1: j 1b")
    assert imm(prog.words[0], 'j') == 0


def test_forward_reference_on_same_line_skips_own_label():
    prog = assemble("1: j 1f\n1: nop")
    assert imm(prog.words[0], 'j') == 4


def test_loop_executes_with_local_labels():
    code = run_exit_code(
        """
            li a0, 0
            li t0, 5
        1:  addi a0, a0, 3
            addi t0, t0, -1
            bnez t0, 1b
            li a7, 93
            ecall
        """
    )
    assert code == 15


def test_same_number_in_two_routines():
    code = run_exit_code(
        """
            li a0, 2
            li a1, 0
        1:  addi a1, a1, 1
            addi a0, a0, -1
            bnez a0, 1b
            li a0, 3
        1:  addi a1, a1, 10
            addi a0, a0, -1
            bnez a0, 1b
            mv a0, a1
            li a7, 93
            ecall
        """
    )
    assert code == 32


def test_data_label_and_la_with_local_names():
    prog = assemble(
        """
        .text
            la a0, 1f
        .data
        1:  .word 7
        """
    )
    assert prog.words  # assembled without error


def test_local_label_with_zero_and_multidigit_numbers():
    prog = assemble("0: nop\n10: nop\n j 0b\n j 10b")
    assert imm(prog.words[2], 'j') == -8
    assert imm(prog.words[3], 'j') == -8


def test_undefined_backward_reference():
    with pytest.raises(AsmError, match="line 1: undefined local label '1b'"):
        assemble("j 1b\n1: nop")


def test_undefined_forward_reference():
    with pytest.raises(AsmError, match="line 3: undefined local label '1f'"):
        assemble("1: nop\n nop\n j 1f")


def test_forward_ref_to_other_number_not_satisfied_by_earlier_label():
    with pytest.raises(AsmError, match="undefined local label '2f'"):
        assemble("2: nop\n1: nop\n j 2f")


def test_symbol_table_does_not_clash_with_user_labels():
    prog = assemble("start: nop\n1: nop\n1: nop\n j 1b")
    assert "start" in prog.symbols
    assert prog.symbols["1$1"] == prog.base + 4
    assert prog.symbols["1$2"] == prog.base + 8


def test_binary_literals_and_hex_are_not_mistaken_for_references():
    stmts = parse_source("li a0, 0b11\nli a1, 0x1f")
    assert stmts[0].operands[1].value == 3
    assert stmts[1].operands[1].value == 31


def test_unrenamed_ref_is_plain_symbol_on_single_line_parse():
    from rv32.asm_parse import parse_line

    assert parse_line("j 1f").operands == [Symbol("1f")]
