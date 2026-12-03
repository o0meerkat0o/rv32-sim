# rv32-sim

A RISC-V (RV32I) assembler and instruction-set simulator written in Python.

The goal is a small, readable toolchain: assemble RV32I source into machine code, run it on a simulator, and check the simulator against the official RISC-V compliance tests. Later stages add a cycle-accurate 5-stage pipeline model with hazard handling.

## Status

Early development. See [ROADMAP.md](ROADMAP.md) for what is done and what is next.

## Layout

- `rv32/` the library (register file, memory, decoder, CPU, assembler)
- `tests/` pytest test suite
- `docs/` design notes and the dev log

## Running the tests

```
python -m pytest
```
