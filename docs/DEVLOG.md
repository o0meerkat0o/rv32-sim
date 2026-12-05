# Dev log

## 2026-12-05
- Added `rv32/decode.py` with `extract_fields`, which splits a 32-bit instruction word into opcode, rd, funct3, rs1, rs2 and funct7. Fields are returned as raw bits for every format; per-format meaning is left to later decode steps.
