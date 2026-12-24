# Roadmap

Work proceeds in small steps. Each step leaves the test suite passing.

## Stage 1: Core state
- [x] Project skeleton
- [x] Register file (x0 hardwired to zero)
- [x] Byte-addressable little-endian memory

## Stage 2: Decode
- [x] Instruction field extraction (opcode, rd, rs1, rs2, funct3, funct7)
- [x] Immediate decoding for I, S, B, U, J formats
- [x] Disassembler for readable traces

## Stage 3: Execute (RV32I)
- [x] Arithmetic and logic (register and immediate forms)
- [x] Shifts, comparisons
- [x] Loads and stores (byte, half, word, sign and zero extension)
- [x] Branches and jumps (JAL, JALR)
- [x] LUI, AUIPC
- [x] ECALL / EBREAK and a halt convention
- [x] FENCE as a no-op

## Stage 4: Assembler
- [x] Tokenizer and parser
- [x] Labels and two-pass resolution
- [x] Numeric local labels (`1:`, `1f`, `1b`)
- [x] Pseudo-instructions (li, mv, j, ret, nop, ...)
- [x] Directives (.text, .data, .word, .byte, .asciz)
- [x] GNU directive aliases (`.short`, `.long`, `.2byte`, `.4byte`, `.skip`) and `.space N, fill`
- [x] `.fill REPEAT, SIZE, VALUE`
- [x] `.section` (text/data families), `.rodata`, `.bss`, and ignored compiler metadata directives
- [x] Named constants (`.equ` / `.set`)
- [x] Constant expressions in operands (`COUNT*4+1`, `(1<<n)-1`, `~0xF`)
- [x] Label offsets in operands (`la a0, buf+4`, `.word table+8`)
- [x] Command-line interface: assemble, run, trace

## Stage 5: Verification
- [ ] Run official riscv-tests rv32ui programs (needs a toolchain to build them)
- [x] Self-checking rv32ui-style programs (arithmetic, branches, jumps, loads, stores, LUI/AUIPC)
- [x] GitHub Actions CI
- [x] Differential tests against a reference where available (no external simulator is installed here, so an independent oracle in the tests is used)

## Stage 6: Microarchitecture
- [x] Single-cycle model with cycle counts
- [x] 5-stage pipeline (IF, ID, EX, MEM, WB)
- [x] Data hazards: forwarding and load-use stalls
- [x] Control hazards: flush, simple branch prediction
- [x] Pipeline diagram output and CPI statistics

## Stage 7: Polish
- [x] Architecture write-up in docs/
- [x] Example programs (fibonacci, sorting, string routines)
- [x] Packaging (pip-installable, `rv32` command, `--version`)
- [x] Pseudo-instruction names in disassembly (`--pseudo`)
- [ ] Tagged release
