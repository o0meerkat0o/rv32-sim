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

## Stage 4: Assembler
- [x] Tokenizer and parser
- [x] Labels and two-pass resolution
- [x] Pseudo-instructions (li, mv, j, ret, nop, ...)
- [ ] Directives (.text, .data, .word, .byte, .asciz)
- [ ] Command-line interface: assemble, run, trace

## Stage 5: Verification
- [ ] Run official riscv-tests rv32ui programs
- [ ] GitHub Actions CI
- [ ] Differential tests against a reference where available

## Stage 6: Microarchitecture
- [ ] Single-cycle model with cycle counts
- [ ] 5-stage pipeline (IF, ID, EX, MEM, WB)
- [ ] Data hazards: forwarding and load-use stalls
- [ ] Control hazards: flush, simple branch prediction
- [ ] Pipeline diagram output and CPI statistics

## Stage 7: Polish
- [ ] Architecture write-up in docs/
- [ ] Example programs (fibonacci, sorting, string routines)
- [ ] Packaging and a tagged release
