"""RV32I register file: 32 registers of 32 bits, with x0 hardwired to zero."""

MASK32 = 0xFFFFFFFF

ABI_NAMES = [
    "zero", "ra", "sp", "gp", "tp", "t0", "t1", "t2",
    "s0", "s1", "a0", "a1", "a2", "a3", "a4", "a5",
    "a6", "a7", "s2", "s3", "s4", "s5", "s6", "s7",
    "s8", "s9", "s10", "s11", "t3", "t4", "t5", "t6",
]


class RegisterFile:
    def __init__(self):
        self.regs = [0] * 32

    def read(self, i):
        if not 0 <= i < 32:
            raise IndexError(f"register index out of range: {i}")
        return self.regs[i]

    def write(self, i, value):
        if not 0 <= i < 32:
            raise IndexError(f"register index out of range: {i}")
        if i == 0:
            return
        self.regs[i] = value & MASK32

    def read_signed(self, i):
        v = self.read(i)
        if v & 0x80000000:
            return v - (1 << 32)
        return v

    def dump(self):
        lines = []
        for i in range(32):
            lines.append(f"x{i:<2} ({ABI_NAMES[i]:>4}) = 0x{self.regs[i]:08x}")
        return "\n".join(lines)
