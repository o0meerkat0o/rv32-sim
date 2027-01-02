"""Command-line interface: ``assemble``, ``run``, ``trace`` and ``pipeline`` subcommands."""

from __future__ import annotations

import argparse
import sys
from typing import List, Optional, Sequence, TextIO

from . import __version__
from .asm_parse import AsmError
from .assembler import Program, assemble
from .cpu import (
    CPU,
    FD_STDERR,
    FD_STDOUT,
    Halted,
    IllegalInstruction,
    InstructionAddressMisaligned,
    MisalignedAccess,
    UnsupportedSyscall,
)
from .disasm import disassemble, reg_name
from .memory import Memory, MemoryError_
from .pipeline import PREDICTORS, PipelineConfig, PipelineResult, render_diagram, simulate
from .timing import CycleModel, InstrClass, Stats

DEFAULT_MEMORY = 1 << 20
EXIT_TIMEOUT = 124

_RUNTIME_ERRORS = (
    IllegalInstruction,
    MisalignedAccess,
    InstructionAddressMisaligned,
    UnsupportedSyscall,
    MemoryError_,
)


def _int(text: str) -> int:
    return int(text, 0)


def _read_source(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _read_stdin_file(path: Optional[str]) -> bytes:
    """Bytes for the program's stdin: the named file, or nothing."""
    if path is None:
        return b""
    with open(path, "rb") as handle:
        return handle.read()


def _load(program: Program, memory_size: int, stdin: bytes = b"") -> CPU:
    """Build a CPU with the program loaded at its base address.

    pc starts at the program base and sp (x2) at the top of memory. `stdin`
    is the input served to the read syscall.
    """
    memory = Memory(memory_size)
    memory.load_bytes(program.base, program.to_bytes())
    image_end = program.base + len(program.to_bytes())
    cpu = CPU(memory, pc=program.base, stdin=stdin, heap_start=image_end)
    cpu.regs.write(2, memory_size)
    return cpu


def listing(program: Program, pseudo: bool = False) -> List[str]:
    """One line per instruction: address, word, disassembly."""
    lines = []
    for n, word in enumerate(program.words):
        pc = program.base + 4 * n
        lines.append(f"{pc:08x}: {word:08x}  {disassemble(word, pc, pseudo=pseudo)}")
    return lines


def _changes(before: List[int], cpu: CPU) -> str:
    parts = []
    for i in range(1, 32):
        now = cpu.regs.regs[i]
        if now != before[i]:
            parts.append(f"{reg_name(i)}={now:#010x}")
    return " ".join(parts)


def _execute(cpu: CPU, max_steps: Optional[int], trace: Optional[TextIO],
             pseudo: bool = False) -> int:
    """Run to halt or the step limit; return instructions executed."""
    count = 0
    while not cpu.halted and (max_steps is None or count < max_steps):
        pc = cpu.pc
        before = list(cpu.regs.regs)
        word = cpu.memory.load(pc, 4)
        cpu.step()
        count += 1
        if trace is not None:
            line = f"{pc:08x}: {word:08x}  {disassemble(word, pc, pseudo=pseudo)}"
            changed = _changes(before, cpu)
            if changed:
                line += f"  ; {changed}"
            print(line, file=trace)
    return count


def format_stats(stats: Stats) -> List[str]:
    """Render cycle statistics as text lines."""
    lines = [
        f"instructions: {stats.instructions}",
        f"cycles: {stats.cycles}",
        f"cpi: {stats.cpi:.3f}",
    ]
    for kind in InstrClass:
        if stats.by_class[kind]:
            lines.append(f"  {kind.value}: {stats.by_class[kind]}")
    return lines


def _cmd_assemble(args: argparse.Namespace) -> int:
    program = assemble(_read_source(args.source), base=args.base)
    if args.output:
        with open(args.output, "wb") as handle:
            handle.write(program.to_bytes())
    if args.listing or not args.output:
        for line in listing(program, pseudo=args.pseudo):
            print(line)
    return 0


def _flush_output(cpu: CPU) -> None:
    """Emit bytes the program wrote with the write syscall to stdout and stderr."""
    for fd, stream in ((FD_STDOUT, sys.stdout), (FD_STDERR, sys.stderr)):
        data = cpu.output[fd]
        if data:
            stream.write(data.decode("utf-8", errors="replace"))
            stream.flush()
            data.clear()


def _cmd_run(args: argparse.Namespace, trace: bool = False) -> int:
    program = assemble(_read_source(args.source), base=args.base)
    cpu = _load(program, args.memory, _read_stdin_file(args.stdin))
    if args.stats:
        cpu.cycle_model = CycleModel()
    count = _execute(cpu, args.max_steps, sys.stdout if trace else None, pseudo=args.pseudo)
    _flush_output(cpu)
    if not cpu.halted:
        print(f"step limit reached after {count} instructions", file=sys.stderr)
        return EXIT_TIMEOUT
    if args.regs:
        print(cpu.regs.dump())
    if args.stats:
        for line in format_stats(cpu.stats):
            print(line)
    if cpu.exit_code is None:
        print(f"ebreak at {cpu.pc:#010x} after {count} instructions", file=sys.stderr)
        return 0
    return cpu.exit_code & 0xFF


def format_pipeline(result: PipelineResult) -> List[str]:
    """Render pipeline totals as text lines."""
    return [
        f"instructions: {result.instructions}",
        f"cycles: {result.cycles}",
        f"cpi: {result.cpi:.3f}",
        f"data stall cycles: {result.data_stall_cycles}",
        f"control bubble cycles: {result.control_bubble_cycles}",
        f"branches: {result.branches}",
        f"mispredictions: {result.mispredictions}",
    ]


def _cmd_pipeline(args: argparse.Namespace) -> int:
    program = assemble(_read_source(args.source), base=args.base)
    cpu = _load(program, args.memory, _read_stdin_file(args.stdin))
    config = PipelineConfig(forwarding=not args.no_forwarding, predictor=args.predictor)
    result = simulate(cpu, config, max_steps=args.max_steps)
    _flush_output(cpu)
    if not cpu.halted:
        print(f"step limit reached after {result.instructions} instructions", file=sys.stderr)
        return EXIT_TIMEOUT
    if args.diagram:
        for line in render_diagram(result, disasm=disassemble, limit=args.diagram_limit):
            print(line)
    for line in format_pipeline(result):
        print(line)
    if cpu.exit_code is None:
        return 0
    return cpu.exit_code & 0xFF


def _cmd_trace(args: argparse.Namespace) -> int:
    return _cmd_run(args, trace=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rv32", description="RV32I assembler and simulator")
    parser.add_argument("--version", action="version", version=f"rv32-sim {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    asm = sub.add_parser("assemble", help="assemble a source file")
    asm.add_argument("source", help="assembly file, or - for stdin")
    asm.add_argument("-o", "--output", help="write the binary image here")
    asm.add_argument("--base", type=_int, default=0, help="load address (default 0)")
    asm.add_argument("--listing", action="store_true", help="print a listing even with -o")
    asm.add_argument("--pseudo", action="store_true",
                     help="show pseudo-instructions (nop, mv, li, ret, ...) in the listing")
    asm.set_defaults(func=_cmd_assemble)

    for name, func, text in (
        ("run", _cmd_run, "assemble and run a program"),
        ("trace", _cmd_trace, "run a program, printing each instruction"),
    ):
        p = sub.add_parser(name, help=text)
        p.add_argument("source", help="assembly file, or - for stdin")
        p.add_argument("--base", type=_int, default=0, help="load address (default 0)")
        p.add_argument("--max-steps", type=_int, default=1_000_000,
                       help="instruction limit (default 1000000)")
        p.add_argument("--memory", type=_int, default=DEFAULT_MEMORY,
                       help="memory size in bytes (default 1 MiB)")
        p.add_argument("--stdin", metavar="FILE",
                       help="file served to the program's read syscall (default: empty)")
        p.add_argument("--regs", action="store_true", help="dump registers after halting")
        p.add_argument("--stats", action="store_true",
                       help="print instruction and cycle counts (default timing model)")
        p.add_argument("--pseudo", action="store_true",
                       help="show pseudo-instructions (nop, mv, li, ret, ...) in the trace")
        p.set_defaults(func=func)

    pipe = sub.add_parser("pipeline", help="run a program on the five-stage pipeline model")
    pipe.add_argument("source", help="assembly file, or - for stdin")
    pipe.add_argument("--base", type=_int, default=0, help="load address (default 0)")
    pipe.add_argument("--max-steps", type=_int, default=1_000_000,
                      help="instruction limit (default 1000000)")
    pipe.add_argument("--memory", type=_int, default=DEFAULT_MEMORY,
                      help="memory size in bytes (default 1 MiB)")
    pipe.add_argument("--stdin", metavar="FILE",
                        help="file served to the program's read syscall (default: empty)")
    pipe.add_argument("--no-forwarding", action="store_true",
                      help="disable bypassing; consumers wait for write-back")
    pipe.add_argument("--predictor", choices=PREDICTORS, default="not-taken",
                      help="branch predictor (default not-taken)")
    pipe.add_argument("--diagram", action="store_true", help="print a pipeline diagram")
    pipe.add_argument("--diagram-limit", type=int, default=40, metavar="N",
                      help="diagram rows to print (default 40)")
    pipe.set_defaults(func=_cmd_pipeline)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except AsmError as exc:
        print(f"error: {exc}", file=sys.stderr)
    except _RUNTIME_ERRORS as exc:
        print(f"runtime error: {exc}", file=sys.stderr)
    except Halted:
        print("runtime error: CPU is halted", file=sys.stderr)
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
