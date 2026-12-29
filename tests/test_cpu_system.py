import pytest

import rvenc as e
from rv32.cpu import CPU, SYS_EXIT, Halted, IllegalInstruction, UnsupportedSyscall
from rv32.memory import Memory


def load_program(words):
    cpu = CPU(Memory(4096))
    for n, w in enumerate(words):
        cpu.memory.store(4 * n, 4, w)
    return cpu


def test_ecall_exit_halts_with_a0_code():
    cpu = load_program([e.ECALL])
    cpu.regs.write(17, SYS_EXIT)
    cpu.regs.write(10, 7)
    cpu.step()
    assert cpu.halted and cpu.exit_code == 7 and cpu.pc == 0


def test_exit_code_keeps_all_32_bits():
    cpu = load_program([e.ECALL])
    cpu.regs.write(17, SYS_EXIT)
    cpu.regs.write(10, 0xFFFFFFFF)
    cpu.step()
    assert cpu.exit_code == 0xFFFFFFFF


def test_ebreak_halts_without_exit_code():
    cpu = load_program([e.EBREAK])
    cpu.step()
    assert cpu.halted and cpu.exit_code is None and cpu.pc == 0


def test_unknown_syscall_raises_and_does_not_halt():
    cpu = load_program([e.ECALL])
    cpu.regs.write(17, 1234)
    with pytest.raises(UnsupportedSyscall) as exc:
        cpu.step()
    assert exc.value.number == 1234 and not cpu.halted and cpu.pc == 0


def test_step_after_halt_raises():
    cpu = load_program([e.EBREAK, e.i("addi", 1, 0, 1)])
    cpu.step()
    with pytest.raises(Halted):
        cpu.step()
    assert cpu.regs.read(1) == 0


@pytest.mark.parametrize("word", [
    e.ECALL | (1 << 7),    # nonzero rd
    e.ECALL | (1 << 15),   # nonzero rs1
    e.ECALL | (1 << 12),   # CSR funct3, not supported
    e.ECALL | (2 << 20),   # unknown funct12
])
def test_other_system_encodings_are_illegal(word):
    cpu = load_program([word])
    with pytest.raises(IllegalInstruction):
        cpu.step()
    assert not cpu.halted


def test_run_executes_until_exit():
    # x10 = 3; x17 = 93; ecall
    cpu = load_program([e.i("addi", 10, 0, 3), e.i("addi", 17, 0, SYS_EXIT), e.ECALL,
                        e.i("addi", 10, 0, 9)])
    assert cpu.run() == 3
    assert cpu.exit_code == 3 and cpu.pc == 8


def test_run_respects_max_steps():
    cpu = load_program([e.jal(0, 0)])  # infinite loop
    assert cpu.run(max_steps=50) == 50
    assert not cpu.halted and cpu.pc == 0


def test_run_on_halted_cpu_does_nothing():
    cpu = load_program([e.EBREAK])
    cpu.run()
    assert cpu.run() == 0
