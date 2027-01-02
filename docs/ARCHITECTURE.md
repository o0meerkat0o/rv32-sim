# Architecture

rv32-sim is a small toolchain: an assembler that turns RV32I source into machine code, a functional simulator that executes it, and timing models that estimate how many cycles it would take. This note describes how the pieces fit together and the decisions behind them.

## Module map

| Module | Role |
| --- | --- |
| `rv32/asm_parse.py` | Tokenizer and parser. Source text becomes a list of `Statement` objects (labels, an operation, typed operands). Nothing is encoded here; the one exception is numeric local labels, which `parse_source` renames to unique symbols. |
| `rv32/assembler.py` | Pseudo-instruction expansion, two-pass label resolution, instruction encoders (`encode_r`, `encode_i`, ...) and directive handling. Produces a `Program`. |
| `rv32/decode.py` | Field extraction and the five immediate decoders (`imm_i`, `imm_s`, `imm_b`, `imm_u`, `imm_j`). Shared by the CPU, the disassembler and the pipeline model. |
| `rv32/disasm.py` | Turns a 32-bit word back into assembly text, used by listings and traces. |
| `rv32/regfile.py` | 32 registers of 32 bits; x0 is hardwired to zero. Also holds the ABI register names. |
| `rv32/memory.py` | Flat, byte-addressable, little-endian memory with bounds checking and `load`, `store`, `load_bytes` and `read_bytes` accessors. |
| `rv32/cpu.py` | Architectural state and `CPU.step`, which fetches, decodes and executes one instruction. |
| `rv32/timing.py` | Single-cycle cost model: instruction classes, per-class cycle counts, `Stats` and CPI. |
| `rv32/pipeline.py` | Trace-driven five-stage pipeline model: hazards, forwarding, branch prediction, diagram output. |
| `rv32/cli.py` | The `python -m rv32` command line (`assemble`, `run`, `trace`, `pipeline`). |

## Data flow

```
source text --parse_source--> [Statement] --assemble_statements--> Program
                                                                     |
                                                  Program.to_bytes() |
                                                                     v
                              Memory <--load_bytes-- image      CPU.step loop
                                                                     |
                                              retired instructions   |
                                                  +------------------+
                                                  v                  v
                                         timing.Stats        pipeline.simulate
```

The dependency direction is strictly downward: `cli` uses everything, `pipeline` uses `cpu` and `decode`, `cpu` uses `decode`, `memory`, `regfile` and `timing`, and `assembler` uses `asm_parse`. The assembler and the CPU do not import each other, so the only contract between them is the RV32I encoding. The tests exploit this: `tests/rvenc.py` builds machine words independently of the assembler, so the CPU is tested without trusting the assembler, and the assembler is tested against known encodings.

## Assembler

Parsing is separate from assembly so that syntax errors carry a line number (`AsmError`) and so the passes work on structured data rather than strings.

**Pseudo-instructions** (`li`, `mv`, `j`, `ret`, `la`, `call`, ...) are expanded to base instructions before any address is assigned. Their size depends only on the statement, never on a label's value: `li` takes one word for values in the 12-bit signed range and two otherwise, while `la`, `call`, `tail` and the global forms `lw rd, label` / `sw rs, label, rt` always take two. That keeps pass one a simple counter and avoids the iterate-until-stable problem that variable-size branches would bring.

**Numeric local labels** (`1:`, referenced as `1f` or `1b`) are handled at the end of parsing. Each definition of `N:` is renamed `N$k`, where k counts the definitions of N so far, and each reference becomes the nearest following (`f`) or preceding (`b`) definition. A label written on the same line as the referencing instruction counts as already defined, so `1: j 1b` loops on itself and `1: j 1f` goes to the next `1:`. The generated names start with a digit, so they cannot clash with user labels, and they appear in `Program.symbols`. An unmatched reference is an error on the referencing line.

**Pass one** walks the statements, gives every instruction a 4-byte slot and records every directive's size. Labels are stored as `(section, offset)` because the data section's base address is not known until the text size is.

**Pass two** knows every symbol address and encodes each instruction. Branch and `jal` operands that are labels become `label - pc`; a numeric operand is taken as the raw byte offset. `%hi(x)` and `%lo(x)` split a value so that `lui` followed by `addi` rebuilds it; because `addi` sign-extends its immediate, `%hi` rounds up by 0x800 when bit 11 of the value is set.

**Layout.** Text is loaded at `base`; the data section follows, rounded up to 4 bytes or to the largest `.align` used in it. `Program.to_bytes()` returns text, zero padding, then data, so the result can be loaded as one image. `.align n` means 2**n bytes, as in GNU as for RISC-V. In `.text`, `.align`, `.p2align` and `.balign` pad with `nop`s up to the boundary (relative to the load address), up to 4096 bytes.

**Range checks.** Immediates, branch offsets and data directives are range-checked with line-numbered errors. Branch and jump offsets must also be even, and data values are accepted over the union of the signed and unsigned ranges of their width (`.byte` takes -128 to 255).

## Functional simulator

`CPU.step` is a decode-and-dispatch on the opcode. Design points:

- **32-bit wraparound.** The register file masks every write to 32 bits, and values are stored unsigned. Signed comparisons, arithmetic shifts and the signed branch conditions convert explicitly with a sign-extension helper.
- **x0.** Writes to x0 are discarded in `RegisterFile.write`, so no instruction needs a special case, including loads, `jal` and `jalr` with `rd = x0`.
- **Sign and zero extension.** Loads use a table from `funct3` to `(width, sign-extend)`. Immediates are sign-extended in `decode.py`, with the B and J immediates reassembled from their scattered bit positions.
- **Alignment.** Loads and stores must be naturally aligned (`MisalignedAccess`), and taken branches and jumps must target a 4-byte-aligned address (`InstructionAddressMisaligned`). `jalr` clears bit 0 of the target before the check, as the specification requires. Out-of-range addresses raise the memory error.
- **Faults are precise.** A faulting instruction changes no architectural state and is not counted in the statistics.
- **FENCE.** `FENCE` (opcode `0x0F`, funct3 0) retires as a no-op: there is one hart and memory is in order. Its fm/pred/succ bits and reserved rd/rs1 fields are ignored. `FENCE.I` (funct3 1) is Zifencei, not RV32I, and stays illegal. The assembler accepts a bare `fence` (iorw, iorw), `fence pred, succ` with letters from `iorw`, and `fence.tso`.
- **Halting.** `ECALL` with `a7 == 93` (or `94`, exit_group) stores `a0` as the exit code and halts; `EBREAK` halts with no exit code. In both cases pc is left pointing at the halting instruction. `ECALL` with `a7 == 64` is `write(fd, buf, count)`: it appends the bytes to `CPU.output[fd]` (fd 1 is stdout, fd 2 is stderr), returns the count in `a0` (or `-EBADF` for another fd) and does not halt; an out-of-range buffer faults before any byte is stored. The CLI prints the buffers after the run. `ECALL` with `a7 == 214` is `brk(addr)`: it moves the program break to `addr` when that lies between the heap start (the end of the loaded image, under the CLI) and the end of memory, and returns the break in `a0`; a request of 0 or an invalid one just returns the current break. Any other syscall number raises `UnsupportedSyscall`. Stepping a halted CPU raises `Halted`.

## Timing models

Timing is deliberately separate from execution. The functional CPU is the single source of truth for what a program does; the timing models only decide what it costs.

**Single-cycle model (`timing.py`).** Each retired instruction is classified (ALU, upper, load, store, branch, jump, system, fence) and charged cycles by a `CycleModel`. The default `UNIT_MODEL` charges one cycle per instruction, so CPI is 1.0. A non-default model can charge extra for loads and for taken branches.

**Pipeline model (`pipeline.py`).** `simulate(cpu, config)` runs the functional CPU to completion, recording each retired instruction, and a scheduler then assigns every instruction a cycle in each of IF, ID, EX, MEM and WB. This trace-driven approach means the pipeline can never disagree with the functional simulator about results, and the scheduler is a short pure function of the instruction stream. The cost is that it cannot model wrong-path execution; wrong-path fetches are accounted for as bubbles instead.

- *Data hazards.* Every source register is needed at the start of EX. With forwarding, ALU results are bypassed from the end of EX and load results from the end of MEM, so only a load followed directly by its consumer stalls (one cycle). Without forwarding a consumer waits for the producer's WB; the register file writes in the first half of a cycle and reads in the second.
- *Control hazards.* Jumps and mispredicted branches resolve in EX and cost two bubbles. The predictor is `not-taken` (default), `btfn` (backward taken, forward not taken, target known in ID so a correct taken prediction costs one bubble) or `bimodal` (2-bit saturating counters indexed by `pc >> 2`, with an ideal branch target buffer).
- *Output.* `PipelineResult` carries per-instruction `Record`s plus totals for cycles, CPI, data stalls, control bubbles and mispredictions; `render_diagram` draws the classic one-row-per-instruction chart.

## Command line

`cli.py` loads the assembled image at `--base`, points pc at it and sets sp to the top of memory. The exit status is the program's exit code masked to a byte, 0 after `EBREAK`, 124 when `--max-steps` is reached, and 1 for assembly errors, runtime faults and I/O errors. `trace` is `run` with one line per retired instruction followed by the registers it changed.

## Testing approach

- `tests/rvenc.py` is an independent test-side encoder, so CPU tests do not depend on the assembler.
- Each CPU test file targets one area (ALU, branches, memory, system) and concentrates on RISC-V corner cases: sign extension, x0 writes, 32-bit wraparound, immediate bit layouts, misaligned access and boundary immediates.
- The example programs in `examples/` are assembled and run end to end, with results checked through the symbol table.
- Pipeline tests use hand-counted cycle totals for small programs, and check that architectural results match the plain CPU.

## Known gaps

- The official `riscv-tests` rv32ui programs are not run yet; they need a toolchain that CI does not have. `tests/test_rv32ui_style.py` covers the same ground with self-checking programs written in this repo's assembler.
- There are no CSRs, no privilege modes and no interrupts. `ECALL` is a host call for exit, read, write and brk only.
- The pipeline model has no caches and assumes separate instruction and data memories.
