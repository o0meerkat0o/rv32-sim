"""Self-checking programs in the style of the official riscv-tests rv32ui suite.

The official programs need a RISC-V toolchain to build, which CI does not
have. These tests follow the same method instead: each case loads operands
with ``li``, runs one instruction through the assembler and simulator, and the
*program itself* compares the result with a literal expected value. On a
mismatch it exits with the case number (1-based), so a failure names the case.
Expected values are written out by hand, not computed with Python operators.
"""

from typing import List, Sequence, Tuple

import pytest

from rv32.assembler import assemble
from rv32.cli import _execute, _load

MEM = 1 << 16

EXIT = "li a7, 93\necall\n"


def run_source(source: str) -> int:
    cpu = _load(assemble(source), MEM)
    _execute(cpu, 100_000, None)
    assert cpu.halted
    assert cpu.exit_code is not None
    return cpu.exit_code


def check_cases(body: Sequence[str]) -> str:
    """Join case snippets; each one jumps to ``fail`` with a0 set on mismatch."""
    return "\n".join(body) + "\nli a0, 0\n" + EXIT + "fail:\n" + EXIT


def expect(n: int, reg: str, value: int) -> str:
    return f"li t6, {value}\nli a0, {n}\nbne {reg}, t6, fail"


RR_CASES: List[Tuple[str, int, int, int]] = [
    ("add", 0, 0, 0), ("add", 1, 1, 2), ("add", 3, 7, 10),
    ("add", 0x7FFFFFFF, 1, -0x80000000), ("add", -1, 1, 0),
    ("add", -0x80000000, -1, 0x7FFFFFFF),
    ("sub", 0, 0, 0), ("sub", 1, 1, 0), ("sub", 3, 7, -4),
    ("sub", -0x80000000, 1, 0x7FFFFFFF), ("sub", 0, 1, -1),
    ("sll", 1, 0, 1), ("sll", 1, 31, -0x80000000), ("sll", 1, 32, 1),
    ("sll", -1, 4, -16), ("sll", 1, 33, 2),
    ("srl", -0x80000000, 31, 1), ("srl", -1, 1, 0x7FFFFFFF),
    ("srl", -1, 32, -1), ("srl", -1, 0, -1),
    ("sra", -0x80000000, 31, -1), ("sra", -0x80000000, 1, -0x40000000),
    ("sra", 0x7FFFFFFF, 31, 0), ("sra", -1, 33, -1),
    ("slt", 0, 0, 0), ("slt", -1, 0, 1), ("slt", 0, -1, 0),
    ("slt", -0x80000000, 0x7FFFFFFF, 1), ("slt", 0x7FFFFFFF, -0x80000000, 0),
    ("sltu", -1, 0, 0), ("sltu", 0, -1, 1), ("sltu", 1, 2, 1),
    ("sltu", 5, 5, 0), ("sltu", 0x7FFFFFFF, -0x80000000, 1),
    ("xor", 0xFF00FF00 - (1 << 32), 0x0F0F0F0F, 0xF00FF00F - (1 << 32)),
    ("or", 0xFF00FF00 - (1 << 32), 0x0F0F0F0F, 0xFF0FFF0F - (1 << 32)),
    ("or", 0, 0, 0),
    ("and", 0xFF00FF00 - (1 << 32), 0x0F0F0F0F, 0x0F000F00),
    ("and", -1, 0x1234, 0x1234),
]

IMM_CASES: List[Tuple[str, int, int, int]] = [
    ("addi", 0, 0, 0), ("addi", 1, 1, 2), ("addi", 0, -2048, -2048),
    ("addi", 0, 2047, 2047), ("addi", 0x7FFFFFFF, 1, -0x80000000),
    ("addi", -0x80000000, -1, 0x7FFFFFFF), ("addi", 5, -5, 0),
    ("slti", 0, 0, 0), ("slti", -1, 0, 1), ("slti", 0, -1, 0),
    ("slti", -0x80000000, -2048, 1), ("slti", 0x7FFFFFFF, 2047, 0),
    ("sltiu", 0, 1, 1), ("sltiu", 0, -1, 1),  # -1 sign-extends to 0xFFFFFFFF
    ("sltiu", -1, -1, 0), ("sltiu", -1, 0, 0), ("sltiu", 5, 5, 0),
    ("xori", 0, -1, -1), ("xori", -1, -1, 0), ("xori", 0xFF, 0x0F, 0xF0),
    ("ori", 0, -1, -1), ("ori", 0xF0, 0x0F, 0xFF), ("ori", 0, 0, 0),
    ("andi", -1, 0x7FF, 0x7FF), ("andi", -1, -1, -1), ("andi", 0xFF, 0x0F, 0x0F),
    ("slli", 1, 0, 1), ("slli", 1, 31, -0x80000000), ("slli", -1, 1, -2),
    ("srli", -0x80000000, 31, 1), ("srli", -1, 0, -1), ("srli", -1, 1, 0x7FFFFFFF),
    ("srai", -0x80000000, 31, -1), ("srai", -0x80000000, 0, -0x80000000),
    ("srai", 0x7FFFFFFF, 30, 1), ("srai", -4, 1, -2),
]


def test_register_register_ops():
    body = []
    for n, (op, a, b, want) in enumerate(RR_CASES, start=1):
        body.append(f"li t0, {a}\nli t1, {b}\n{op} t2, t0, t1\n" + expect(n, "t2", want))
    assert run_source(check_cases(body)) == 0


def test_register_immediate_ops():
    body = []
    for n, (op, a, imm, want) in enumerate(IMM_CASES, start=1):
        body.append(f"li t0, {a}\n{op} t2, t0, {imm}\n" + expect(n, "t2", want))
    assert run_source(check_cases(body)) == 0


def test_failure_reports_case_number():
    """The harness itself must be able to fail, and say which case did."""
    body = [
        "li t0, 1\naddi t2, t0, 1\n" + expect(1, "t2", 2),
        "li t0, 1\naddi t2, t0, 1\n" + expect(2, "t2", 3),
    ]
    assert run_source(check_cases(body)) == 2


@pytest.mark.parametrize("op", ["add", "sub", "sll", "srl", "sra", "slt", "sltu", "xor", "or", "and"])
def test_rr_source_destination_aliasing(op):
    """rd may equal rs1, rs2 or both; the result must use the old values."""
    base = f"li t0, 12\nli t1, 3\n{op} t2, t0, t1\n"
    body = [
        base + f"li t3, 12\nli t4, 3\n{op} t3, t3, t4\n" + "mv t5, t3\n" + "bne t5, t2, fail",
        base + f"li t3, 12\nli t4, 3\n{op} t4, t3, t4\n" + "bne t4, t2, fail",
    ]
    src = "\n".join(f"li a0, {i}\n{b}" for i, b in enumerate(body, start=1))
    assert run_source(src + "\nli a0, 0\n" + EXIT + "fail:\n" + EXIT) == 0


@pytest.mark.parametrize("op,a,b", [("add", 5, 6), ("sub", 5, 6), ("sll", 1, 2), ("xor", 3, 9)])
def test_x0_destination_discards_result_and_reads_zero(op, a, b):
    src = f"""
    li t0, {a}
    li t1, {b}
    {op} x0, t0, t1
    li a0, 1
    bnez x0, fail
    add t2, x0, x0
    li a0, 2
    bnez t2, fail
    li a0, 0
    {EXIT}
fail:
    {EXIT}
"""
    assert run_source(src) == 0


def test_lui_auipc():
    cases = [
        ("lui t2, 0", 0),
        ("lui t2, 1", 0x1000),
        ("lui t2, 0xFFFFF", -0x1000),
        ("lui t2, 0x80000", -0x80000000),
        ("lui t2, 0x7FFFF", 0x7FFFF000),
    ]
    body = [f"{ins}\n" + expect(n, "t2", want) for n, (ins, want) in enumerate(cases, start=1)]
    assert run_source(check_cases(body)) == 0


def test_auipc_is_relative_to_its_own_address():
    src = """
    auipc t0, 0
    auipc t1, 0
    sub t2, t1, t0
    li a0, 1
    li t6, 4
    bne t2, t6, fail
    auipc t3, 1
    auipc t4, 0
    li a0, 2
    sub t5, t3, t4
    li t6, 0xFFC
    bne t5, t6, fail
    li a0, 0
""" + EXIT + "fail:\n" + EXIT
    assert run_source(src) == 0


BRANCH_CASES: List[Tuple[str, int, int, bool]] = [
    ("beq", 0, 0, True), ("beq", 1, 1, True), ("beq", -1, -1, True),
    ("beq", 0, 1, False), ("beq", -1, 1, False),
    ("bne", 0, 1, True), ("bne", 1, 0, True), ("bne", -1, 1, True),
    ("bne", 0, 0, False), ("bne", -1, -1, False),
    ("blt", 0, 1, True), ("blt", -1, 1, True), ("blt", -2, -1, True),
    ("blt", 1, 0, False), ("blt", 1, -1, False), ("blt", 1, 1, False),
    ("blt", -0x80000000, 0x7FFFFFFF, True),
    ("bge", 1, 0, True), ("bge", 1, 1, True), ("bge", 1, -1, True),
    ("bge", -1, -2, True), ("bge", 0, 1, False), ("bge", -1, 1, False),
    ("bge", 0x7FFFFFFF, -0x80000000, True),
    ("bltu", 0, 1, True), ("bltu", 1, -1, True), ("bltu", 0x7FFFFFFF, -0x80000000, True),
    ("bltu", -1, 1, False), ("bltu", 1, 1, False), ("bltu", -0x80000000, 0x7FFFFFFF, False),
    ("bgeu", -1, 1, True), ("bgeu", 1, 1, True), ("bgeu", -0x80000000, 0x7FFFFFFF, True),
    ("bgeu", 0, 1, False), ("bgeu", 1, -1, False),
]


def test_branches_taken_and_not_taken():
    body = []
    for n, (op, a, b, taken) in enumerate(BRANCH_CASES, start=1):
        # a0 = n, t2 = 1 when the branch is taken, 0 when it falls through.
        body.append(
            f"li t0, {a}\nli t1, {b}\nli t2, 0\n{op} t0, t1, taken{n}\nj done{n}\ntaken{n}:\nli t2, 1\ndone{n}:\n"
            + expect(n, "t2", 1 if taken else 0)
        )
    assert run_source(check_cases(body)) == 0


def test_branch_backward_and_forward_offsets():
    src = """
    li t0, 0
    li t1, 5
loop:
    addi t0, t0, 1
    bne t0, t1, loop
    li a0, 1
    li t6, 5
    bne t0, t6, fail
    li t2, 0
    beq x0, x0, skip
    li t2, 99
skip:
    li a0, 2
    bnez t2, fail
    li a0, 0
""" + EXIT + "fail:\n" + EXIT
    assert run_source(src) == 0


def test_jal_links_address_of_next_instruction():
    src = """
    jal ra, target
back:
    j fail
target:
    la t0, back
    li a0, 1
    bne ra, t0, fail
    jal x0, after         # x0 as link register discards the address
    j fail
after:
    li a0, 2
    bnez x0, fail
    li a0, 0
""" + EXIT + "fail:\n" + EXIT
    assert run_source(src) == 0


def test_jalr_clears_bit_zero_and_links():
    src = """
    la t0, dest
    addi t0, t0, 1        # set bit 0; JALR must clear it
    jalr t1, 0(t0)
back:
    j fail
dest:
    la t2, back
    li a0, 1
    bne t1, t2, fail
    li a0, 0
""" + EXIT + "fail:\n li a0, 9\n" + EXIT
    assert run_source(src) == 0


def test_jalr_reads_base_before_writing_link():
    """jalr rd, 0(rd) must jump through the old value of rd."""
    src = """
    la t0, dest
    jalr t0, 0(t0)
    j fail
dest:
    li a0, 0
""" + EXIT + "fail:\n li a0, 1\n" + EXIT
    assert run_source(src) == 0


def test_loads_extend_correctly():
    src = """
    la t0, data
    lb t1, 0(t0)
    li a0, 1
    li t6, -128
    bne t1, t6, fail
    lbu t1, 0(t0)
    li a0, 2
    li t6, 128
    bne t1, t6, fail
    lh t1, 2(t0)
    li a0, 3
    li t6, -32768
    bne t1, t6, fail
    lhu t1, 2(t0)
    li a0, 4
    li t6, 32768
    bne t1, t6, fail
    lw t1, 4(t0)
    li a0, 5
    li t6, -1
    bne t1, t6, fail
    lb t1, 5(t0)
    li a0, 6
    li t6, -1
    bne t1, t6, fail
    lb t1, 1(t0)
    li a0, 7
    li t6, 0x7F
    bne t1, t6, fail
    li a0, 0
""" + EXIT + "fail:\n" + EXIT + """
    .data
    .align 2
data:
    .byte 0x80, 0x7F
    .half 0x8000
    .word 0xFFFFFFFF
"""
    assert run_source(src) == 0


def test_stores_write_only_their_width_little_endian():
    src = """
    la t0, buf
    li t1, 0x11223344
    sw t1, 0(t0)
    li t2, 0xAABBCCDD
    sb t2, 1(t0)          # only the low byte (0xDD) is stored
    sh t2, 2(t0)          # only the low half (0xCCDD) is stored
    lw t3, 0(t0)
    li t6, 0xCCDDDD44
    li a0, 1
    bne t3, t6, fail
    lbu t4, 0(t0)
    li t6, 0x44
    li a0, 2
    bne t4, t6, fail
    lbu t4, 3(t0)
    li t6, 0xCC
    li a0, 3
    bne t4, t6, fail
    li a0, 0
""" + EXIT + "fail:\n" + EXIT + """
    .data
    .align 2
buf:
    .word 0
"""
    assert run_source(src) == 0


def test_negative_load_store_offsets():
    src = """
    la t0, buf
    addi t0, t0, 8
    li t1, 0x5A5A5A5A
    sw t1, -4(t0)
    lw t2, -4(t0)
    li a0, 1
    bne t2, t1, fail
    li a0, 0
""" + EXIT + "fail:\n" + EXIT + """
    .data
    .align 2
buf:
    .space 16
"""
    assert run_source(src) == 0
