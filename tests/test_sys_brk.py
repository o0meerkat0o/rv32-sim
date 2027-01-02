import rvenc as e
from rv32.assembler import assemble
from rv32.cli import _load
from rv32.cpu import CPU, SYS_BRK
from rv32.memory import Memory


def make_cpu(request, heap_start=0x200, size=4096):
    cpu = CPU(Memory(size), heap_start=heap_start)
    cpu.memory.store(0, 4, e.ECALL)
    cpu.regs.write(17, SYS_BRK)
    cpu.regs.write(10, request)
    return cpu


def test_syscall_number():
    assert SYS_BRK == 214


def test_query_with_zero_returns_current_break():
    cpu = make_cpu(0)
    cpu.step()
    assert cpu.regs.read(10) == 0x200 and cpu.brk == 0x200
    assert not cpu.halted and cpu.pc == 4 and cpu.stats.instructions == 1


def test_grow_and_shrink():
    cpu = make_cpu(0x400)
    cpu.step()
    assert cpu.regs.read(10) == 0x400 and cpu.brk == 0x400
    cpu.pc = 0
    cpu.regs.write(17, SYS_BRK)
    cpu.regs.write(10, 0x300)
    cpu.step()
    assert cpu.regs.read(10) == 0x300 and cpu.brk == 0x300


def test_request_equal_to_heap_start_is_allowed():
    cpu = make_cpu(0x200)
    cpu.step()
    assert cpu.regs.read(10) == 0x200


def test_request_below_heap_start_is_refused():
    cpu = make_cpu(0x1FF)
    cpu.step()
    assert cpu.regs.read(10) == 0x200 and cpu.brk == 0x200


def test_request_past_memory_is_refused_and_end_is_allowed():
    cpu = make_cpu(4097)
    cpu.step()
    assert cpu.regs.read(10) == 0x200
    cpu = make_cpu(4096)
    cpu.step()
    assert cpu.regs.read(10) == 4096


def test_huge_unsigned_request_is_refused():
    # 0xFFFFFFFF is a large address, not -1.
    cpu = make_cpu(0xFFFFFFFF)
    cpu.step()
    assert cpu.regs.read(10) == 0x200


def test_default_heap_start_is_zero():
    cpu = CPU(Memory(64))
    assert cpu.heap_start == 0 and cpu.brk == 0


def test_cli_loader_starts_heap_after_the_image():
    program = assemble("li a7, 214\nli a0, 0\necall\n.data\nbuf: .word 1, 2\n", base=0x100)
    cpu = _load(program, 1 << 16)
    assert cpu.heap_start == 0x100 + len(program.to_bytes())
    assert cpu.brk == cpu.heap_start
    while not cpu.halted:
        cpu.step()
        if cpu.stats.instructions == 3:
            break
    assert cpu.regs.read(10) == cpu.heap_start
