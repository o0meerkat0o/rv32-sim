import pytest

import rvenc as e
from rv32.cpu import CPU, FD_STDIN, FD_STDOUT, SYS_READ
from rv32.memory import Memory, MemoryError_


def make_cpu(stdin, fd=FD_STDIN, addr=0x100, count=5):
    cpu = CPU(Memory(4096), stdin=stdin)
    cpu.memory.store(0, 4, e.ECALL)
    cpu.regs.write(17, SYS_READ)
    cpu.regs.write(10, fd)
    cpu.regs.write(11, addr)
    cpu.regs.write(12, count)
    return cpu


def test_read_copies_bytes_and_returns_count():
    cpu = make_cpu(b"hello world")
    cpu.step()
    assert cpu.memory.read_bytes(0x100, 5) == b"hello"
    assert cpu.regs.read(10) == 5
    assert not cpu.halted and cpu.pc == 4 and cpu.stats.instructions == 1


def test_short_read_returns_what_is_left():
    cpu = make_cpu(b"abc", count=10)
    cpu.step()
    assert cpu.regs.read(10) == 3
    assert cpu.memory.read_bytes(0x100, 4) == b"abc\x00"


def test_consecutive_reads_continue_where_the_last_stopped():
    cpu = make_cpu(b"abcdef", count=4)
    cpu.step()
    cpu.pc = 0
    cpu.regs.write(10, FD_STDIN)
    cpu.regs.write(17, SYS_READ)
    cpu.step()
    assert cpu.regs.read(10) == 2
    assert cpu.memory.read_bytes(0x100, 2) == b"ef"


def test_end_of_input_returns_zero():
    cpu = make_cpu(b"")
    cpu.step()
    assert cpu.regs.read(10) == 0


def test_zero_count_returns_zero_and_keeps_input():
    cpu = make_cpu(b"abc", count=0)
    cpu.step()
    assert cpu.regs.read(10) == 0 and cpu.stdin_pos == 0


@pytest.mark.parametrize("fd", [FD_STDOUT, 2, 3, 0xFFFFFFFF])
def test_other_fds_return_ebadf(fd):
    cpu = make_cpu(b"abc", fd=fd)
    cpu.step()
    assert cpu.regs.read(10) == (-9) & 0xFFFFFFFF
    assert cpu.stdin_pos == 0
    assert cpu.memory.read_bytes(0x100, 3) == b"\x00\x00\x00"


def test_out_of_range_buffer_faults_without_consuming_input():
    cpu = make_cpu(b"hello", addr=4094, count=5)
    with pytest.raises(MemoryError_):
        cpu.step()
    assert cpu.stdin_pos == 0 and cpu.pc == 0 and cpu.stats.instructions == 0


def test_buffer_ending_exactly_at_memory_end_is_allowed():
    cpu = make_cpu(b"hello", addr=4091, count=5)
    cpu.step()
    assert cpu.memory.read_bytes(4091, 5) == b"hello"


def test_default_stdin_is_empty():
    cpu = CPU(Memory(4096))
    cpu.memory.store(0, 4, e.ECALL)
    cpu.regs.write(17, SYS_READ)
    cpu.regs.write(12, 8)
    cpu.step()
    assert cpu.regs.read(10) == 0
