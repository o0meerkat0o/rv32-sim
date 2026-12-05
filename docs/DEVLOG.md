# Dev log

## 2026-12-05
- Added `rv32/decode.py` with `extract_fields`, which splits a 32-bit instruction word into opcode, rd, funct3, rs1, rs2 and funct7. Fields are returned as raw bits for every format; per-format meaning is left to later decode steps.
- Added `imm_i`, `imm_s`, `imm_b`, `imm_u` and `imm_j` to `rv32/decode.py`. All return signed Python ints; U-type values are interpreted as signed 32-bit with the low 12 bits zero. B and J offsets always have bit 0 clear. Tests use independent encoders in the test file and round-trip boundary values, plus single-bit checks for the scattered B/J bit layouts.
