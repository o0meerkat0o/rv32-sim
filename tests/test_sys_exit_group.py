import pytest

import rvenc as e
from rv32.cli import main
from rv32.cpu import CPU, SYS_EXIT, SYS_EXIT_GROUP, UnsupportedSyscall
from rv32.memory import Memory


def make_cpu(number, code):
    cpu = CPU(Memory(4096))
    cpu.memory.store(0, 4, e.ECALL)
    cpu.regs.write(17, number)
    cpu.regs.write(10, code)
    return cpu


def test_exit_group_number():
    assert SYS_EXIT_GROUP == 94 and SYS_EXIT == 93


def test_exit_group_halts_with_code():
    cpu = make_cpu(SYS_EXIT_GROUP, 7)
    cpu.step()
    assert cpu.halted and cpu.exit_code == 7
    assert cpu.pc == 0 and cpu.stats.instructions == 1


def test_exit_group_keeps_full_32_bit_code():
    cpu = make_cpu(SYS_EXIT_GROUP, 0xFFFFFFFF)
    cpu.step()
    assert cpu.exit_code == 0xFFFFFFFF


def test_neighbouring_syscall_numbers_still_unsupported():
    for number in (92, 95):
        cpu = make_cpu(number, 0)
        with pytest.raises(UnsupportedSyscall):
            cpu.step()
        assert not cpu.halted and cpu.stats.instructions == 0


def test_cli_exit_status_from_exit_group(tmp_path, capsys):
    src = tmp_path / "p.s"
    src.write_text("li a7, 94\nli a0, 300\necall\n")
    assert main(["run", str(src)]) == 300 & 0xFF
