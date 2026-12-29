import pytest

import rvenc as e
from rv32.cli import main
from rv32.cpu import CPU, FD_STDERR, FD_STDOUT, SYS_WRITE
from rv32.memory import Memory, MemoryError_


def make_cpu(fd, addr, count):
    cpu = CPU(Memory(4096))
    cpu.memory.store(0, 4, e.ECALL)
    cpu.memory.load_bytes(0x100, b"hello world")
    cpu.regs.write(17, SYS_WRITE)
    cpu.regs.write(10, fd)
    cpu.regs.write(11, addr)
    cpu.regs.write(12, count)
    return cpu


def test_write_stdout_collects_bytes_and_returns_count():
    cpu = make_cpu(FD_STDOUT, 0x100, 5)
    cpu.step()
    assert bytes(cpu.output[FD_STDOUT]) == b"hello"
    assert cpu.regs.read(10) == 5
    assert not cpu.halted and cpu.pc == 4 and cpu.stats.instructions == 1


def test_write_stderr_is_separate():
    cpu = make_cpu(FD_STDERR, 0x106, 5)
    cpu.step()
    assert bytes(cpu.output[FD_STDERR]) == b"world"
    assert bytes(cpu.output[FD_STDOUT]) == b""


def test_write_zero_length_at_any_in_range_address():
    cpu = make_cpu(FD_STDOUT, 0x100, 0)
    cpu.step()
    assert cpu.regs.read(10) == 0 and bytes(cpu.output[FD_STDOUT]) == b""


def test_write_bad_fd_returns_negative_ebadf():
    cpu = make_cpu(3, 0x100, 5)
    cpu.step()
    assert cpu.regs.read(10) == (-9) & 0xFFFFFFFF
    assert bytes(cpu.output[FD_STDOUT]) == b""


def test_write_out_of_range_faults_without_partial_output():
    cpu = make_cpu(FD_STDOUT, 4090, 20)
    with pytest.raises(MemoryError_):
        cpu.step()
    assert bytes(cpu.output[FD_STDOUT]) == b"" and cpu.pc == 0
    assert cpu.stats.instructions == 0


def test_write_at_top_of_address_space_faults():
    cpu = make_cpu(FD_STDOUT, 0xFFFFFFFF, 2)
    with pytest.raises(MemoryError_):
        cpu.step()


PROGRAM = """\
.data
msg: .asciz "hi\\n"
.text
  li a0, 1
  la a1, msg
  li a2, 3
  li a7, 64
  ecall
  li a0, 4
  li a7, 93
  ecall
"""


def test_cli_run_prints_program_output(tmp_path, capsys):
    path = tmp_path / "p.s"
    path.write_text(PROGRAM)
    assert main(["run", str(path)]) == 4
    assert capsys.readouterr().out == "hi\n"
