"""Global load/store pseudo-instructions: ``lw rd, label`` and ``sw rs, label, rt``."""

import pytest

from rv32.asm_parse import AsmError
from rv32.assembler import assemble
from rv32.cli import _execute, _load

HALT = "li a7, 93\nli a0, 0\necall\n"


def run(source: str):
    program = assemble(source)
    cpu = _load(program, 1 << 16)
    _execute(cpu, 10_000, None)
    assert cpu.halted
    return cpu, program


def test_load_expands_to_auipc_and_load():
    prog = assemble("lw t0, val\n.data\nval: .word 7")
    assert len(prog.words) == 2
    assert prog.words[0] & 0x7F == 0x17      # auipc
    assert prog.words[1] & 0x7F == 0x03      # load
    assert (prog.words[0] >> 7) & 0x1F == 5  # auipc writes the destination itself


@pytest.mark.parametrize("op,raw,expected", [
    ("lw", "0x80000001", 0x80000001),
    ("lh", "0x8001", 0xFFFF8001),            # sign extended
    ("lhu", "0x8001", 0x8001),
    ("lb", "0x81", 0xFFFFFF81),
    ("lbu", "0x81", 0x81),
])
def test_global_loads_extend_correctly(op, raw, expected):
    directive = {"lw": ".word", "lh": ".half", "lhu": ".half",
                 "lb": ".byte", "lbu": ".byte"}[op]
    cpu, _ = run(f"{op} t0, val\n{HALT}.data\nval: {directive} {raw}")
    assert cpu.regs.read(5) == expected


def test_global_store_writes_memory_and_clobbers_scratch_register():
    cpu, prog = run(f"li t0, 0x12345678\nsw t0, out, t1\n{HALT}.data\nout: .word 0")
    assert cpu.memory.load(prog.symbols["out"], 4) == 0x12345678
    # t1 holds only the auipc (high) part of the address, within 2 KiB of the label.
    assert 0 <= prog.symbols["out"] - cpu.regs.read(6) < 2048 or \
        -2048 <= prog.symbols["out"] - cpu.regs.read(6) < 2048


def test_global_byte_and_half_stores_truncate():
    cpu, prog = run(f"li t0, 0x1234ABCD\nsb t0, b, t1\nsh t0, h, t1\n{HALT}"
                    ".data\nb: .word 0\nh: .word 0")
    assert cpu.memory.load(prog.symbols["b"], 4) == 0xCD
    assert cpu.memory.load(prog.symbols["h"], 4) == 0xABCD


def test_label_offset_and_far_address_carry():
    # A large .space pushes the label past a %hi carry boundary (bit 11 set).
    src = f"lw t0, tail+4\n{HALT}.data\n.space 0x7FC\ntail: .word 1, 99"
    cpu, _ = run(src)
    assert cpu.regs.read(5) == 99


def test_load_into_x0_is_discarded():
    cpu, _ = run(f"lw zero, val\n{HALT}.data\nval: .word 5")
    assert cpu.regs.read(0) == 0


def test_store_requires_scratch_register():
    with pytest.raises(AsmError):
        assemble("sw t0, val\n.data\nval: .word 0")


def test_undefined_label_is_reported():
    with pytest.raises(AsmError):
        assemble("lw t0, missing")


def test_register_offset_forms_unchanged():
    prog = assemble("lw t0, 4(t1)\nsw t0, 8(t1)")
    assert len(prog.words) == 2
