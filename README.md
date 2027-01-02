# rv32-sim

A RISC-V (RV32I) assembler and instruction-set simulator written in Python.

The goal is a small, readable toolchain: assemble RV32I source into machine code, run it on a simulator, and check the simulator against the official RISC-V compliance tests. Later stages add a cycle-accurate 5-stage pipeline model with hazard handling.

## Status

Early development. See [ROADMAP.md](ROADMAP.md) for what is done and what is next.

## Layout

- `rv32/` the library (register file, memory, decoder, CPU, assembler)
- `tests/` pytest test suite
- `examples/` sample assembly programs (Fibonacci table, bubble sort, string routines, hello world and an upper-casing stdin filter using the write and read syscalls)
- `docs/` the [architecture note](docs/ARCHITECTURE.md) and the dev log

## Installation

```
pip install .
rv32 --version
```

Installing provides an `rv32` command that takes the same subcommands as `python -m rv32`.

## Usage

```
python -m rv32 assemble prog.s [-o prog.bin] [--base ADDR] [--listing]
python -m rv32 run prog.s [--max-steps N] [--memory BYTES] [--regs]
python -m rv32 trace prog.s
python -m rv32 pipeline prog.s [--no-forwarding] [--predictor not-taken|btfn|bimodal] [--diagram]
# add --stats to run or trace to print cycle counts and CPI
```

`run` loads the program at `--base` (default 0), sets pc to it and sp to the top of memory, and exits with the program's `ECALL` exit code (a0 & 0xFF). `trace` does the same and prints each executed instruction with the registers it changed. Use `-` as the file name to read from stdin.

## Running the tests

Tests also run on every push through GitHub Actions (`.github/workflows/ci.yml`) on Python 3.9, 3.12 and 3.13.

```
python -m pytest
```
