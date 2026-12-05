# Dev log

## 2026-12-05
- Added `rv32/decode.py` with `extract_fields`, which splits a 32-bit instruction word into opcode, rd, funct3, rs1, rs2 and funct7. Fields are returned as raw bits for every format; per-format meaning is left to later decode steps.
- Added `imm_i`, `imm_s`, `imm_b`, `imm_u` and `imm_j` to `rv32/decode.py`. All return signed Python ints; U-type values are interpreted as signed 32-bit with the low 12 bits zero. B and J offsets always have bit 0 clear. Tests use independent encoders in the test file and round-trip boundary values, plus single-bit checks for the scattered B/J bit layouts.

## 2026-12-05 (disassembler)
- Added `rv32/disasm.py` with `disassemble(word, pc=None)`, covering all RV32I instructions in ABI register names. Branch and jump offsets print as signed byte offsets, with the absolute target (wrapped to 32 bits) as a comment when `pc` is given. Words that are not valid RV32I (reserved funct3/funct7 values, nonzero rd on ebreak/ecall, the all-zero word) print as `.word 0x...` instead of raising, so traces can run over data. Fence is not decoded yet and falls into that case.
