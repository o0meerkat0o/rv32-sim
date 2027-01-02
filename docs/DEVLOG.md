# Dev log

## 2026-12-05
- Added `rv32/decode.py` with `extract_fields`, which splits a 32-bit instruction word into opcode, rd, funct3, rs1, rs2 and funct7. Fields are returned as raw bits for every format; per-format meaning is left to later decode steps.
- Added `imm_i`, `imm_s`, `imm_b`, `imm_u` and `imm_j` to `rv32/decode.py`. All return signed Python ints; U-type values are interpreted as signed 32-bit with the low 12 bits zero. B and J offsets always have bit 0 clear. Tests use independent encoders in the test file and round-trip boundary values, plus single-bit checks for the scattered B/J bit layouts.

## 2026-12-05 (disassembler)
- Added `rv32/disasm.py` with `disassemble(word, pc=None)`, covering all RV32I instructions in ABI register names. Branch and jump offsets print as signed byte offsets, with the absolute target (wrapped to 32 bits) as a comment when `pc` is given. Words that are not valid RV32I (reserved funct3/funct7 values, nonzero rd on ebreak/ecall, the all-zero word) print as `.word 0x...` instead of raising, so traces can run over data. Fence is not decoded yet and falls into that case.

## 2026-12-05 (execute: ALU, LUI, AUIPC)
- Added `rv32/cpu.py` with a `CPU` class (registers, memory, pc) and `step()`, which fetches and executes one instruction. This step covers the register and immediate arithmetic/logic/shift/compare instructions plus LUI and AUIPC. Anything else raises `IllegalInstruction`, which carries the word and pc; architectural state is left untouched when that happens.
- Shift amounts use only the low 5 bits of rs2 (or the shamt field). SLTIU sign-extends the immediate before the unsigned comparison. Reserved funct7 values (including the M-extension ones) are rejected rather than silently decoded as base instructions. All results are masked to 32 bits and the pc wraps at 2**32.
- Added `from __future__ import annotations` to `cpu.py` and `disasm.py` so the `int | None` annotations work on Python 3.9, which `pyproject.toml` still allows.
- Tests live in `tests/test_cpu_alu.py`, with small instruction encoders in `tests/rvenc.py` that are reused by later execute tests.

## 2026-12-05 (execute: loads and stores)
- `CPU.step()` now handles LB/LH/LW/LBU/LHU and SB/SH/SW. The effective address is `rs1 + signed imm`, wrapped to 32 bits. Sub-word loads sign- or zero-extend as the opcode requires; stores write only their width.
- Misaligned halfword and word accesses raise `MisalignedAccess` (carrying address and size) instead of being split into bytes. Faults, whether misaligned, out of range or illegal, are checked before any register, memory or pc update, so a faulting instruction leaves state unchanged. Reserved width encodings (funct3 of 3, 6 or 7 for loads, 3 or above for stores) raise `IllegalInstruction`.
- Tests are in `tests/test_cpu_mem.py`; `tests/rvenc.py` gained load and store encoders.

## 2026-12-07 (execute: branches and jumps)
- `CPU.step()` now executes BEQ/BNE/BLT/BGE/BLTU/BGEU, JAL and JALR. Branch targets are `pc + imm_b`, JAL targets `pc + imm_j`, JALR targets `(rs1 + imm_i) & ~1`; all wrap to 32 bits. JAL and JALR write `pc + 4` to rd (a no-op for x0), and JALR reads rs1 before writing rd so `jalr x1, 8(x1)` works.
- The core implements base RV32I without the C extension, so a taken branch or jump to an address that is not 4-byte aligned raises the new `InstructionAddressMisaligned` before any state changes (no link write, pc unchanged). A branch that is not taken never checks its target. Reserved branch funct3 values (2, 3) and JALR with nonzero funct3 raise `IllegalInstruction`.
- Tests are in `tests/test_cpu_branch.py`; `tests/rvenc.py` gained `branch`, `jal` and `jalr` encoders.

## 2026-12-07 (execute: ECALL, EBREAK, halt convention)
- Halt convention: `ECALL` with a7 (x17) = 93 halts the CPU and records a0 as `exit_code`; `EBREAK` halts with `exit_code = None`. In both cases pc is left pointing at the halting instruction and `CPU.halted` becomes true. Stepping a halted CPU raises `Halted`. An ECALL with any other a7 raises `UnsupportedSyscall` and leaves the CPU running and unchanged.
- Only the exact words 0x00000073 (ECALL) and 0x00100073 (EBREAK) are accepted in the SYSTEM opcode; nonzero rd/rs1, other funct12 values and CSR funct3 values raise `IllegalInstruction`.
- Added `CPU.run(max_steps=None)`, which steps until halt or the step limit and returns the number of instructions executed.
- Tests are in `tests/test_cpu_system.py`.

## 2026-12-07 (assembler: tokenizer and parser)
- Added `rv32/asm_parse.py`. `parse_source(text)` returns a list of `Statement` objects (line number, leading labels, lower-cased mnemonic or directive, operands). A line may carry several labels, and a label-only line yields a statement with no `op`. Blank and comment-only lines are dropped. Comments start with `#` or `;` and are ignored inside string and character literals.
- Operands parse to `Register` (x0-x31, ABI names, `fp`), `Immediate` (decimal, `0x`, `0b`, `0o`, `_` separators, character literals), `Symbol`, `StringLiteral` (bytes, with `\n \t \r \0 \\ \" \'` and `\xHH` escapes), `Reloc` (`%hi(...)` and `%lo(...)`) and `MemRef` (`offset(base)`, with the offset optional). Errors raise `AsmError` with the 1-based source line.
- Nothing is range-checked or resolved yet: immediates keep their written value and symbols stay names. Label resolution and encoding come in the next steps.
- Tests are in `tests/test_asm_parse.py`.

## 2026-12-08 (assembler: labels and two-pass resolution)
- Added `rv32/assembler.py` with `assemble(source, base=0)`, returning a `Program` (base address, encoded words, symbol table, `to_bytes()` for the little-endian image). Pass one gives each instruction a 4-byte slot and records label addresses (stacked labels and a trailing label are allowed); pass two encodes with the full table, so forward and backward references both work.
- Covers every base RV32I instruction the CPU executes. A `Symbol` in a branch or `jal` target is pc-relative; a plain number there is the raw byte offset. A symbol in an integer position is the label's absolute address, and `%hi`/`%lo` split a value with the usual rounding so that a negative low half is compensated in the high part. `jalr` accepts both `rd, rs1, imm` and `rd, imm(rs1)`.
- Field encoders range-check their input: 12-bit immediates and offsets, shift amounts 0-31, branch offsets (even, -4096..4094), jump offsets (even, within +-1 MiB), and U-type immediates (signed or unsigned 20-bit). Every failure surfaces as an `AsmError` with the source line. Duplicate and undefined labels, wrong operand counts and kinds, and unknown mnemonics are also reported that way.
- Pseudo-instructions and directives are still rejected (directives with a specific message); they are the next roadmap items.
- Tests are in `tests/test_assembler.py`: comparison against the reference encoders in `tests/rvenc.py`, immediate edge values, label resolution, and an assembled loop run on the CPU.

## 2026-12-08 (assembler: pseudo-instructions)
- Pseudo-instructions are expanded to base instructions in pass one, before addresses are assigned, so a label on a pseudo points at its first word. Expansion size depends only on the statement, never on label values: `li` takes one word for values in -2048..2047 and otherwise `lui` plus `addi` (the `addi` is dropped when the low 12 bits are zero); `la`, `call` and `tail` always take two words.
- Supported: `nop`, `mv`, `not`, `neg`, `seqz`, `snez`, `sltz`, `sgtz`, `beqz`, `bnez`, `bgez`, `bltz`, `blez`, `bgtz`, `bgt`, `ble`, `bgtu`, `bleu`, `j`, one-operand `jal` and `jalr`, `jr`, `ret`, `li`, `la`, `call`, `tail`.
- `li` accepts -2^31..2^32-1 and wraps to 32 bits, so `li a0, -1` and `li a0, 0xFFFFFFFF` assemble identically. It requires a numeric immediate; a label there is an error that points to `la`. `la`, `call` and `tail` are pc-relative (`auipc` plus `addi` or `jalr`) and need a label; the low half is computed against the `auipc` address so a negative low half is compensated in the high part.
- Tests are in `tests/test_pseudo.py`, including running `li` values on the CPU and a call/ret round trip.

## 2026-12-09 (assembler: directives)
- Added `.text`, `.data`, `.byte`, `.half`, `.word`, `.ascii`, `.asciz`/`.string`, `.space`/`.zero` and `.align`; `.globl`/`.global` are accepted and ignored. Instructions are only valid in `.text` and data directives only in `.data`; `.align` up to 2 is a no-op in `.text` since instructions are already word aligned.
- Layout: text is loaded at `base`, and the data section follows it, rounded up to 4 bytes or to the largest `.align` used in the data section. Pass one records labels as (section, offset) and resolves them once the text size is known, so `la` and `.word label` can reference data and text labels in either direction.
- `Program` gained `data_base` and `data`. `text_bytes()` returns just the instructions; `to_bytes()` returns text, zero padding up to `data_base`, then data, so it can be loaded as one image. `.align n` means 2**n bytes, as in GNU as for RISC-V.
- Integer directives range-check against both the signed and unsigned limits of their width (for example `.byte` accepts -128..255) and store two's complement little-endian. Errors carry source line numbers.
- Tests are in `tests/test_directives.py`, including a program that loads signed and unsigned values from its own data section on the CPU.

## 2026-12-10 (command-line interface)
- Added `rv32/cli.py` and `rv32/__main__.py`, so `python -m rv32 <assemble|run|trace>` works. `assemble` prints a listing (address, word, disassembly) or writes the binary image with `-o`; `run` assembles and executes; `trace` is `run` that prints one line per executed instruction, followed by `; reg=value` for each register that changed (x0 never appears).
- Program loading: the image from `Program.to_bytes()` goes at `--base`, pc starts there and sp (x2) is set to the top of memory, which is 1 MiB unless `--memory` says otherwise.
- Exit status: the ECALL exit code masked to a byte; 0 after EBREAK (a note goes to stderr); 124 when `--max-steps` (default 1,000,000) is reached; 1 for assembly errors, runtime faults (illegal instruction, misaligned access, out-of-range memory, unsupported syscall) and I/O errors.
- Tests are in `tests/test_cli.py`.

## 2026-12-10 (continuous integration)
- Added `.github/workflows/ci.yml`: install pytest and run the suite on every push to main and on pull requests, across Python 3.9 (the minimum in `pyproject.toml`), 3.12 and 3.13. Testing the oldest supported version matters because newer-only syntax could otherwise slip in unnoticed.
- The riscv-tests and differential-testing items stay open; they need a toolchain or external binaries that are not available in CI yet.

## 2026-12-10 (example programs)
- Added `examples/fibonacci.s` (fills a 16-entry table), `examples/bubble_sort.s` (signed in-place sort using `call`/`ret`) and `examples/strings.s` (`strlen`, `strcmp`, in-place `reverse`). Each exits with status 0 and leaves results in its data section, so they can be run with `python -m rv32 run` and inspected in tests.
- `tests/test_examples.py` runs each program on the CPU and checks memory through the symbol table. The sort test includes INT_MIN, INT_MAX and duplicates to exercise signed comparison; the sort and string routines are also re-run with substituted data for empty, single-element and already-sorted inputs, equal and prefix strings, and a byte above 0x7F to confirm `lbu` zero-extends in `strcmp`.

## 2026-12-11 (single-cycle timing model)
- Added `rv32/timing.py`: `InstrClass` (alu, upper, load, store, branch, jump, system), `CycleModel` (cycles per class plus a taken-branch penalty) and `Stats` (instruction and cycle totals, per-class counts, CPI). The CPU now records one entry per successfully retired instruction; instructions that fault are not counted, and the halting ECALL/EBREAK counts as a system instruction.
- `CPU` takes an optional `cycle_model`. The default, `UNIT_MODEL`, charges one cycle for everything, so existing behaviour and CPI 1.0 are unchanged. `CycleModel()` models a two-cycle load and a one-cycle penalty for any taken branch, including a branch whose target is the next instruction.
- `python -m rv32 run --stats` (and `trace --stats`) prints instruction count, cycles, CPI and a per-class breakdown using `CycleModel()`.
- This is the baseline the pipeline stages will be compared against. Tests are in `tests/test_timing.py` and `tests/test_cli.py`.

## 2026-12-11 (five-stage pipeline model)
- Added `rv32/pipeline.py`: a trace-driven model. The functional `CPU` still executes every instruction; `simulate(cpu, config)` records each retired instruction and schedules it through IF, ID, EX, MEM and WB in order, returning a `Record` per instruction (stage cycles, data stalls, control bubbles) and totals for cycles, CPI and both kinds of lost cycle. Architectural results are unchanged, which a test checks.
- Hazards: all source registers are needed at the start of EX. With forwarding (`PipelineConfig(forwarding=True)`, the default) ALU results are bypassed from EX and load results from MEM, so only a load followed directly by a user of its result stalls, for one cycle. Without forwarding a consumer waits until the producer's WB, since the register file writes in the first half of a cycle and reads in the second; back-to-back dependencies cost two cycles and a gap of one instruction costs one. x0 never creates a dependency, and the exit ECALL counts as reading a7 and a0.
- Control: branches and jumps resolve in EX. Branches are predicted not taken, so a taken branch or any jump that changes pc costs two bubbles; a stall on the branch's own operands is counted as a data stall rather than a bubble. A jump whose target is the next sequential address is indistinguishable from fall-through and is not flushed. Branch prediction is still open on the roadmap.
- Also added `render_diagram`, which draws one row per instruction and one column per cycle (a lowercase letter marks a cycle held in IF or ID). A CLI subcommand comes next. Tests are in `tests/test_pipeline.py`.

## 2026-12-11 (pipeline command)
- Added `python -m rv32 pipeline <file>`: assembles, runs the program on the pipeline model and prints instructions, cycles, CPI, data stall cycles and control bubble cycles. `--no-forwarding` turns bypassing off, `--diagram` prints the stage diagram (first 40 rows, changed with `--diagram-limit`), and `--max-steps`, `--memory` and `--base` match `run`. The exit status follows the program's exit code, as in `run`.
- Tests are in `tests/test_cli.py`: totals for a load-use program, slower cycle count without forwarding, diagram row limit, the step limit and runtime errors.

## 2026-12-12 (branch prediction)
- `PipelineConfig` gained `predictor` (`not-taken`, `btfn`, `bimodal`) and `bimodal_entries`. `not-taken` is the default and reproduces the earlier numbers exactly. `btfn` predicts backward branches taken and forward ones not taken; the target is known in ID, so a correct taken prediction costs one bubble. `bimodal` keeps 2-bit saturating counters indexed by `pc >> 2` (initially weakly not taken) and assumes an ideal branch target buffer, so a correct taken prediction is free. A wrong prediction, in either direction, resolves in EX and costs two bubbles. Jumps are unchanged and still cost two.
- A branch whose target is the next instruction is treated as not taken, since it is indistinguishable from fall-through in the trace.
- `PipelineResult` now carries `branches` and `mispredictions`, and `python -m rv32 pipeline` prints both and accepts `--predictor`.
- Tests are in `tests/test_pipeline.py` and `tests/test_cli.py`: hand-counted bubble totals for loops under each predictor, counter hysteresis across a nested loop, a branch stalled on a load, validation of the options, and unchanged architectural results.

## 2026-12-13 (architecture write-up)
- Added `docs/ARCHITECTURE.md`: module map, data flow from source to timing, assembler passes and layout, functional simulator rules (wraparound, x0, extension, alignment, halting), the two timing models, the CLI contract and the testing approach, plus known gaps.
- `tests/test_docs.py` checks that every module in `rv32/` appears in the note, that every module the note names exists, and that the README links to it, so the note is flagged when modules are added or renamed.

## 2026-12-14 (packaging)
- `pyproject.toml` now declares a setuptools build backend, the README as the long description, and an `rv32` console script pointing at `rv32.cli:main`. The version is read from `rv32.__version__` so it is defined in one place. A wheel builds and contains the entry point.
- Added `rv32 --version` (also `python -m rv32 --version`), which prints `rv32-sim <version>`.
- `tests/test_packaging.py` checks the version format, the flag's output, single-sourcing of the version, the entry point and that no subpackage is left out of the package list. Tagging a release is still open.

## 2026-12-14 (differential tests)
- Added `tests/test_differential.py`. A small oracle, written separately from `rv32/cpu.py` using plain integers (floor division, modulo, no lookup tables shared with the CPU), executes one instruction on a copy of the state. Random instructions of every RV32I class are run on both with seeded random registers, biased towards edge values (0, 1, 31, 32, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF), with aliased registers and x0 destinations, and the registers, pc and a data window of memory are compared.
- Misaligned loads, stores and jump targets must raise on the CPU exactly when the oracle says so. JALR targets are cleared of bit 0 before the alignment check.
- No external simulator (spike, qemu) is available in this environment, so the oracle stands in as the reference. Temporarily breaking SRA or the JALR bit-0 clearing in the CPU makes the tests fail. Running the official riscv-tests programs is still open.

## 2026-12-14 (FENCE)
- FENCE was missing: the base ISA includes it, but the CPU raised IllegalInstruction for opcode 0x0F, so any program using it (including the riscv-tests programs) could not run. It now retires as a no-op, ignoring fm/pred/succ and the reserved rd/rs1 fields. FENCE.I (funct3 1) stays illegal because it belongs to Zifencei.
- `timing.py` gained an `InstrClass.FENCE` class and a `CycleModel.fence` cost (default 1). The disassembler prints `fence`, and the assembler accepts a bare `fence` (iorw, iorw). Operands are rejected rather than silently dropped.
- Tests are in `tests/test_fence.py`: register state untouched across odd field values, reserved funct3 values illegal, per-class cycle accounting, assembler and disassembler round trip, and no false load-use stall in the pipeline model.

## 2026-12-15 (rv32ui-style tests)
- Added `tests/test_rv32ui_style.py`. The official riscv-tests programs cannot be built here, so these follow their method: each case loads operands, runs one instruction and the program itself compares the result with a hand-written literal, exiting with the case number on a mismatch. A test that deliberately fails checks that the case number is reported.
- Coverage: every register-register and register-immediate ALU operation with boundary values (shift amounts of 32 and 33, SLT against INT_MIN, SLTIU with a sign-extended immediate), rd aliasing rs1/rs2, x0 as destination and source, LUI/AUIPC, all six branches in both outcomes, JAL/JALR link values, JALR clearing bit 0 and reading its base before writing rd, load sign/zero extension, partial-width stores and negative offsets.
- Numeric local labels (`1f`, `2b`) are not supported by the assembler; the tests use named labels. The official-suite roadmap item stays open.

## 2026-12-15 (numeric local labels)
- The assembler now accepts numeric local labels as in GNU as: `1:` may be defined any number of times, `1f` refers to the next definition and `1b` to the previous one. This was a noted gap, since the riscv-tests programs and most compiler output use them.
- Handled in `rv32/asm_parse.py` by `resolve_local_labels`, run at the end of `parse_source`: definitions are renamed `N$k` and references rewritten, including inside `%hi`/`%lo` and memory operands, so the assembler needs no change. A label on the same line as a reference counts as defined (`1: j 1b` is a self-loop). Unmatched references raise `AsmError` with the line of the reference.
- Tests are in `tests/test_local_labels.py`: branch and jump offsets in both directions, reuse of one number, same-line cases, `0` and multi-digit numbers, loops that run, data labels, undefined references, and that `0b11` / `0x1f` are still numbers.

## 2026-12-17 (named constants)
- Added `.equ NAME, value` and `.set NAME, value`. Constants were missing, so programs had to repeat magic numbers. The directive is handled in `rv32/asm_parse.py` by `resolve_constants`, run after local-label resolution: later uses are replaced by the number (including in `li`, `%hi`/`%lo`, `offset(reg)` and data directives), so `li` still picks its size from the value and addresses are unaffected.
- A constant must be a number or an earlier constant and must be defined before use. Redefinition, or a name shared with a label (before or after), raises `AsmError`.
- Tests are in `tests/test_equ.py`.

## 2026-12-17 (constant expressions)
- Operands can now be constant expressions: `+ - * / % << >> & | ^ ~`, unary `+`/`-`, parentheses, numbers, character literals and `.equ` constants, with C precedence. Before this, `li a0, N+4` or `.word 1<<3` was a syntax error, which forced hand-computed numbers next to every `.equ`.
- `rv32/asm_parse.py` parses an operand that is made only of expression tokens (with at least one operator, and valid grammar) into an `Expr`, and `resolve_constants` evaluates it to an `Immediate`, so the assembler proper is unchanged. This works in immediates, `offset(reg)`, `%hi`/`%lo`, data directives and `.equ` values (`.equ BYTES, WORDS*4`). `li` still sizes itself from the final value and range checks apply to the result.
- Division and modulo truncate towards zero, `>>` is an arithmetic shift on the unbounded value, and shift counts outside 0..64 and division by zero raise `AsmError` with the source line. Labels cannot appear in expressions yet (only constants defined earlier), so `la a0, x+4` is still open. `4(8)` remains a syntax error.
- Tests are in `tests/test_expressions.py`.

## 2026-12-19 (label offsets)
- Operands of the form `label + expr` or `label - expr` are now accepted, so `la a0, buf+4`, `lw t0, buf+8(zero)`, `.word table+8` and `beq x0, x0, top+4` work. This was the open item noted after constant expressions; before it, pointing into the middle of a buffer needed a separate label.
- `Symbol` gained an `addend` field. The offset side is evaluated by the existing constant evaluator in `resolve_constants` (so `.equ` names and arithmetic work there), and the assembler adds the addend to the label address, including the pc-relative `auipc`/`addi` pair used by `la`, whose %hi part is computed from the final address so carries are handled.
- Only `label ± constant` is supported; the offset cannot contain another label, and `4+buf` is still rejected. Addresses wrap to 32 bits in data words.
- Tests are in `tests/test_symbol_offsets.py`.

## 2026-12-20 (constant before label)
- `constant + label` now works wherever `label + constant` did (`la a0, 4+buf`, `.word 8+buf`, `(2*8)+buf`). It was the remaining asymmetry noted after label offsets.
- The prefix is evaluated by the existing constant evaluator and becomes the `Symbol` addend. A prefix with a shift or bitwise operator outside parentheses (`1<<2+buf`) is rejected, since C precedence would make that `1<<(2+buf)`. `4-buf` stays unsupported because it needs a negated label.
- Tests added to `tests/test_symbol_offsets.py`.

## 2026-12-20 (alignment directives)
- Added `.balign N` (alignment in bytes, must be a power of two) and `.p2align N` (alias of `.align`, a power of two exponent). Compiler output and hand-written GNU-style sources use both spellings, and only `.align` was accepted.
- All three share one helper, `_alignment_bytes`, in `rv32/assembler.py`. As before, they raise the data section alignment (and so the data base) and pad within `.data`; in `.text` an alignment of up to 4 bytes is a no-op because instructions are word aligned, and anything larger is an error. Limit is 4096 bytes.
- Tests added to `tests/test_directives.py`: padding, no-op cases, data base movement, the text-section rule and bad operands (non power of two, zero, negative, too large).

## 2026-12-21 (directive aliases and fill)
- Added the GNU spellings `.short`/`.2byte` (same as `.half`), `.long`/`.4byte` (same as `.word`) and `.skip` (same as `.space`), and an optional fill byte for `.space`/`.skip` (`.space 16, 0xAA`). Hand-written and compiler-generated sources use these, and they were rejected as unknown directives.
- The aliases share the range checks of the originals. The fill must be in [-128, 255]; `.zero` takes no fill. The old test that rejected `.space 1, 2` now rejects `.space 1, 2, 3`.
- Tests added to `tests/test_directives.py`.

## 2026-12-21 (section and metadata directives)
- Added `.section NAME[, flags]`, `.rodata` and `.bss`, plus silently ignored `.type`, `.size`, `.file`, `.option`, `.attribute`, `.ident`, `.local` and `.weak`. Compiler-style sources start with lines like `.section .text.init,"ax",@progbits` and `.type main, @function`, which failed in the operand parser (`@function`, `.-main`).
- Those directives are recognised in `parse_line` before operand parsing, so their operands are not interpreted; `.section` keeps only its name. Names under `.text`, `.init` and `.fini` select the code section; `.data`, `.rodata`, `.bss`, `.sdata`, `.sbss` and `.srodata` (and dotted suffixes) select the data section. Anything else is an error. `.rodata` and `.bss` share the single data section and `.bss` is not zero-fill only, since there is one image.
- `.option` is ignored, so `.option rvc` is not honoured; compressed instructions are not supported anyway.
- Tests are in `tests/test_sections.py`.

## 2026-12-22 (global loads and stores)
- Added the GNU global-access pseudos: `lb/lh/lw/lbu/lhu rd, label` and `sb/sh/sw rs, label, rt`. They expand to `auipc` plus the memory instruction with a pc-relative low part, so data can be read or written by name without a separate `la`. Label offsets work (`lw t0, table+4`).
- The load form uses `rd` as its own scratch register; the store form needs an explicit scratch register `rt`, which is clobbered (it ends up holding the high part of the address). A store with no scratch register is an error. Both always take two words, so pass one sizing is unchanged.
- The second half is an internal op `_pcrel_mem_lo:<op>` that reuses the pc-relative low-part computation from `la`/`call`.
- Tests are in `tests/test_global_mem.py`: sign/zero extension per width, truncating stores, a label past a %hi carry boundary, x0 as destination and the error cases.

## 2026-12-22 (fence operands)
- `fence` now accepts predecessor and successor sets (`fence rw, rw`, `fence w, r`, `fence ow, i`) and `fence.tso` is recognised. Previously only the bare `fence` was accepted and any operands were an error, which rejected the spellings used in compiler output and atomics-style code.
- Sets are letters from `iorw` in any order and case; an unknown letter, a missing operand, an offset or a number is an error. The bits go in pred [27:24] and succ [23:20] with fm = 0; `fence.tso` is the fixed word 0x8330000F.
- The disassembler prints the sets (`fence w, r`) and `fence.tso`, and keeps plain `fence` for the default iorw, iorw and for words with an empty set or a non-zero fm that the assembler cannot produce. Execution is unchanged: all fences remain no-ops.
- Tests are in `tests/test_fence.py`: encodings, error cases, assemble/disassemble round trips and execution.

## 2026-12-22 (octal escapes, malformed strings)
- String and character literals now accept octal escapes (`\101`, `\12`, `\0`), one to three digits as in GNU as, with the value wrapping to a byte. Previously only `\0` worked, and any other `\<digit>` was an unknown escape.
- A string operand containing an unescaped quote is now an error. `.asciz "a" "b"` used to be accepted and emitted the bytes `a" "b`, silently producing the wrong data.
- Tests are in `tests/test_string_escapes.py`.

## 2026-12-23 (pseudo-instruction disassembly)
- `disassemble(word, pc, pseudo=True)` now prints the pseudo-instruction that assembles to a canonical encoding: `nop`, `mv`, `li` (small immediates from x0), `not`, `neg`, `seqz`, `snez`, `sltz`, `sgtz`, `beqz`, `bnez`, `j`, `jal`, `jr`, `jalr` and `ret`. The default output is unchanged, since existing traces and tests rely on the base spelling.
- Only exact canonical patterns are rewritten; forms with a non-zero offset or a different link register stay as base instructions. A write to x0 is still shown as a pseudo (`mv zero, a1`) because that is what the encoding means.
- The CLI gains `--pseudo` on `assemble`, `run` and `trace`.
- Tests are in `tests/test_disasm_pseudo.py` (including re-assembling the printed text to the same word) and `tests/test_cli.py`.

## 2026-12-23 (alignment in the text section)
- `.align`, `.p2align` and `.balign` in `.text` now pad with `nop`s up to the requested boundary, measured from the load address. Before, anything above 4 bytes was an error, which rejected compiler output such as `.align 4` before a loop or function.
- Labels placed before the directive stay before the padding. Alignments of 4 or less add nothing; non-power-of-two `.balign` values and exponents above 12 are still errors.
- The two older tests that expected an error for `.align 3` and `.balign 8` in text now check the padding. New tests are in `tests/test_text_align.py`.

## 2026-12-24 (.fill directive)
- Added `.fill REPEAT[, SIZE[, VALUE]]` to the data section. SIZE defaults to 1 and VALUE to 0; SIZE can be 0 to 8 bytes. The value is written little-endian, and for sizes above 4 it is zero-extended past the 32-bit value, as GNU as does.
- Values are range-checked against the unit width (so `.fill 1, 1, 256` is an error and `-1` wraps to `0xff`), a VALUE may be a label or constant expression, and REPEAT * SIZE is capped at 16 MiB. `.fill` outside `.data` is an error like the other data directives.
- Tests are in `tests/test_fill.py`.

## 2026-12-24 (instruction fetch alignment)
- `CPU.step` now raises `InstructionAddressMisaligned` when the pc is not 4-byte aligned, before any fetch. Previously a CPU constructed with, say, `pc=2` fetched an unaligned word and executed it, even though branch and jump targets were already checked. Without the C extension all instructions are 4-byte aligned, so the fault is the correct behaviour.
- The check comes before the memory range check, and a faulting step changes no state and counts no instruction. The pipeline model propagates the fault unchanged.
- Tests are in `tests/test_fetch_alignment.py`.

## 2026-12-26 (memory API)
- `Memory` now has type hints, and a `read_bytes(addr, n)` method that returns a copy of a byte range with the same bounds check as the other accessors. It is the counterpart of `load_bytes` and lets callers inspect memory without reaching into `data`.
- Constructing a memory of zero, negative or more than 2^32 bytes is now a `ValueError`; before, a non-positive size produced a memory that rejected every access, and a size beyond the 32-bit address space could never be fully addressed.
- Tests are in `tests/test_memory.py`.

## 2026-12-29 (write syscall)
- `ECALL` with `a7 == 64` now implements `write(fd, buf, count)` so programs can print. Bytes for fd 1 and fd 2 are collected in `CPU.output`; `a0` receives the count, or `-9` (EBADF) for any other fd. The CPU keeps running after the call.
- The buffer is read before anything is stored, so an out-of-range range raises the memory error and leaves no partial output. A faulting call retires nothing.
- `run`, `trace` and `pipeline` print the collected output (stdout and stderr) after execution finishes, so it does not interleave with trace lines.
- The old unsupported-syscall test used number 64; it now uses 1234. New tests are in `tests/test_sys_write.py`.

## 2026-12-30 (read syscall)
- `ECALL` with `a7 == 63` now implements `read(fd, buf, count)` for fd 0. `CPU` takes an optional `stdin` byte string; each call copies up to `count` unread bytes to `buf` and returns the number copied in `a0`. At end of input it returns 0, and any other fd returns `-9` (EBADF). The CPU keeps running after the call.
- The buffer is written before input is consumed, so an out-of-range buffer raises the memory error without losing input, and a faulting call retires nothing.
- `run`, `trace` and `pipeline` gain `--stdin FILE` to supply the input; without it the program sees an empty stdin.
- Tests are in `tests/test_sys_read.py` and `tests/test_cli.py`.

## 2027-01-01 (syscall examples)
- Added `examples/hello.s` (prints a greeting with the write syscall) and `examples/upper.s` (reads stdin until end of input, upper-cases ASCII letters, writes them to stdout). Together they exercise both console syscalls end to end, including reads that return fewer bytes than requested and inputs longer than the 64-byte buffer.
- `upper.s` is checked against a Python reference for empty input, mixed case, bytes just outside `a`-`z`, non-ASCII bytes and inputs of exactly one buffer and several buffers. Tests are in `tests/test_examples.py`.

## 2027-01-02 (exit_group)
- `ECALL` with `a7 == 94` (exit_group) now halts the CPU exactly like exit (93), with `a0` as the exit code. C runtimes on Linux end programs with exit_group, so programs built that way previously stopped with `UnsupportedSyscall`.
- Neighbouring numbers (92, 95) are still unsupported and fault without changing state. Tests are in `tests/test_sys_exit_group.py`.

## 2027-01-02 (brk)
- `ECALL` with `a7 == 214` now implements `brk(addr)` with Linux semantics, so programs that grow a heap no longer stop with `UnsupportedSyscall`. `CPU` takes a `heap_start` (default 0) and keeps the current break in `CPU.brk`. A request inside `[heap_start, memory size]` moves the break; anything else, including 0 and addresses past the end of memory, leaves it unchanged. Either way `a0` receives the current break and the CPU keeps running.
- The CLI sets `heap_start` to the end of the loaded image. The break is not bounded by the stack, and memory is not zeroed when it moves.
- Tests are in `tests/test_sys_brk.py`.
