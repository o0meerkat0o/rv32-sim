"""Run the programs in examples/ and check the memory they leave behind."""

from pathlib import Path
from typing import List, Tuple

import pytest

from rv32.assembler import Program, assemble
from rv32.cli import _load, _execute
from rv32.cpu import CPU

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
MEM = 1 << 16


def run_example(name: str, memory: int = MEM) -> Tuple[CPU, Program]:
    program = assemble((EXAMPLES / name).read_text())
    cpu = _load(program, memory)
    _execute(cpu, 100_000, None)
    assert cpu.halted
    assert cpu.exit_code == 0
    return cpu, program


def words(cpu: CPU, addr: int, n: int, signed: bool = False) -> List[int]:
    return [cpu.memory.load(addr + 4 * i, 4, signed=signed) for i in range(n)]


def cstring(cpu: CPU, addr: int) -> bytes:
    end = addr
    while cpu.memory.data[end]:
        end += 1
    return bytes(cpu.memory.data[addr:end])


def test_fibonacci_table():
    cpu, prog = run_example("fibonacci.s")
    expected = [0, 1]
    while len(expected) < 16:
        expected.append(expected[-1] + expected[-2])
    assert words(cpu, prog.symbols["fibs"], 16) == expected
    assert expected[-1] == 610


def test_bubble_sort_signed_order():
    cpu, prog = run_example("bubble_sort.s")
    original = [5, -3, 0x7FFFFFFF, 0, -(2**31), 42, -1, 5, 1]
    got = words(cpu, prog.symbols["array"], 9, signed=True)
    assert got == sorted(original)
    assert got[0] == -(2**31) and got[-1] == 0x7FFFFFFF


def test_bubble_sort_handles_other_inputs():
    """Reuse the routine with different data by rewriting the data section."""
    source = (EXAMPLES / "bubble_sort.s").read_text()
    head, _, _ = source.partition("count:")
    for values in ([1], [2, 1], [3, 3, 3], [9, 8, 7, 6, 5, 4, 3, 2, 1, 0], []):
        text = head + f"count: .word {len(values)}\narray: .word {', '.join(map(str, values)) or '0'}\n"
        program = assemble(text)
        cpu = _load(program, MEM)
        _execute(cpu, 100_000, None)
        assert cpu.exit_code == 0
        assert words(cpu, program.symbols["array"], len(values), signed=True) == sorted(values)


def test_strings():
    cpu, prog = run_example("strings.s")
    sym = prog.symbols
    assert cpu.memory.load(sym["length"], 4) == 13
    # 'R' (0x52) - 'r' (0x72) at the first difference
    assert cpu.memory.load(sym["order"], 4, signed=True) == -0x20
    assert cstring(cpu, sym["buf"]) == b"desserts"
    # the source strings are untouched
    assert cstring(cpu, sym["msg"]) == b"Hello, RISC-V"


def _run_strings_with(msg: str, other: str, buf: str):
    source = (EXAMPLES / "strings.s").read_text()
    head, _, _ = source.partition("        .data")
    text = (
        head
        + f'        .data\nmsg: .asciz "{msg}"\nother: .asciz "{other}"\nbuf: .asciz "{buf}"\n'
        + "        .align 2\nlength: .word 0\norder: .word 0\n"
    )
    program = assemble(text)
    cpu = _load(program, MEM)
    _execute(cpu, 100_000, None)
    assert cpu.exit_code == 0
    return cpu, program.symbols


@pytest.mark.parametrize(
    "msg,other,expected_sign",
    [("", "", 0), ("abc", "abc", 0), ("abc", "abd", -1), ("abd", "abc", 1),
     ("ab", "abc", -1), ("abc", "ab", 1), ("", "a", -1)],
)
def test_strcmp_and_strlen_edge_cases(msg, other, expected_sign):
    cpu, sym = _run_strings_with(msg, other, "x")
    diff = cpu.memory.load(sym["order"], 4, signed=True)
    assert (diff > 0) - (diff < 0) == expected_sign
    assert cpu.memory.load(sym["length"], 4) == len(msg)


@pytest.mark.parametrize("text", ["", "a", "ab", "abc", "racecar", "0123456789"])
def test_reverse_edge_cases(text):
    cpu, sym = _run_strings_with("x", "x", text)
    assert cstring(cpu, sym["buf"]) == text[::-1].encode()


def test_strcmp_treats_bytes_as_unsigned():
    # lbu, not lb: a byte >= 0x80 compares greater than ASCII
    cpu, sym = _run_strings_with("a", "\\xe9", "x")
    assert cpu.memory.load(sym["order"], 4, signed=True) == 0x61 - 0xE9


def run_with_stdin(name: str, stdin: bytes) -> CPU:
    program = assemble((EXAMPLES / name).read_text())
    cpu = _load(program, MEM, stdin)
    _execute(cpu, 100_000, None)
    assert cpu.halted and cpu.exit_code == 0
    return cpu


def test_hello_writes_greeting_to_stdout():
    cpu = run_with_stdin("hello.s", b"")
    assert bytes(cpu.output[1]) == b"Hello, RISC-V!\n"
    assert bytes(cpu.output[2]) == b""


@pytest.mark.parametrize(
    "text",
    [b"", b"hello, world\n", b"MiXeD 123 `{@[\n", b"\x00\xff\xe1abc", b"a" * 64, b"z" * 200],
)
def test_upper_matches_reference(text):
    cpu = run_with_stdin("upper.s", text)
    expected = bytes(c - 32 if 97 <= c <= 122 else c for c in text)
    assert bytes(cpu.output[1]) == expected
