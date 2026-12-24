import pytest

import rvenc as e
from rv32.asm_parse import AsmError
from rv32.assembler import assemble

NOP = e.i("addi", 0, 0, 0)
ADD = e.i("addi", 10, 0, 1)


def test_align_pads_code_with_nops():
    prog = assemble("addi a0, zero, 1\n.align 4\nadd_here: addi a0, zero, 1")
    assert prog.words == [ADD] + [NOP] * 3 + [ADD]
    assert prog.symbols["add_here"] == 16


def test_already_aligned_adds_nothing():
    prog = assemble(".align 3\naddi a0, zero, 1\n.align 2\naddi a0, zero, 1")
    assert prog.words == [ADD, ADD]


def test_balign_and_p2align():
    assert len(assemble("nop\n.balign 16\nnop").words) == 5
    assert len(assemble("nop\n.p2align 3\nnop").words) == 3


def test_align_respects_base_address():
    prog = assemble("l: nop\n.balign 16\nm: nop", base=8)
    assert prog.symbols["m"] == 16
    assert len(prog.words) == 3


def test_label_before_align_stays_before_padding():
    prog = assemble("nop\nl: .align 3\nnop")
    assert prog.symbols["l"] == 4


def test_bad_text_alignment():
    with pytest.raises(AsmError):
        assemble("nop\n.balign 12\nnop")
    with pytest.raises(AsmError):
        assemble(".align 13\nnop")


def test_branch_over_padding():
    prog = assemble("beq zero, zero, end\n.align 4\nnop\nend: nop")
    assert prog.words[0] == e.branch("beq", 0, 0, prog.symbols["end"])
