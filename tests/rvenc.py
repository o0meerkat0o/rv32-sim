"""Tiny instruction encoders for building test programs."""

M32 = 0xFFFFFFFF


def r_type(funct7: int, rs2: int, rs1: int, funct3: int, rd: int, opcode: int = 0x33) -> int:
    return (funct7 << 25) | (rs2 << 20) | (rs1 << 15) | (funct3 << 12) | (rd << 7) | opcode


def i_type(imm: int, rs1: int, funct3: int, rd: int, opcode: int = 0x13) -> int:
    return ((imm & 0xFFF) << 20) | (rs1 << 15) | (funct3 << 12) | (rd << 7) | opcode


def u_type(imm20: int, rd: int, opcode: int) -> int:
    return ((imm20 & 0xFFFFF) << 12) | (rd << 7) | opcode


R_OPS = {
    "add": (0x00, 0), "sub": (0x20, 0), "sll": (0x00, 1), "slt": (0x00, 2),
    "sltu": (0x00, 3), "xor": (0x00, 4), "srl": (0x00, 5), "sra": (0x20, 5),
    "or": (0x00, 6), "and": (0x00, 7),
}
I_OPS = {"addi": 0, "slti": 2, "sltiu": 3, "xori": 4, "ori": 6, "andi": 7}


def r(name: str, rd: int, rs1: int, rs2: int) -> int:
    funct7, funct3 = R_OPS[name]
    return r_type(funct7, rs2, rs1, funct3, rd)


def i(name: str, rd: int, rs1: int, imm: int) -> int:
    return i_type(imm, rs1, I_OPS[name], rd)


def shift_i(name: str, rd: int, rs1: int, shamt: int) -> int:
    funct3, funct7 = {"slli": (1, 0x00), "srli": (5, 0x00), "srai": (5, 0x20)}[name]
    return r_type(funct7, shamt, rs1, funct3, rd, 0x13)


def lui(rd: int, imm20: int) -> int:
    return u_type(imm20, rd, 0x37)


def auipc(rd: int, imm20: int) -> int:
    return u_type(imm20, rd, 0x17)


LOADS = {"lb": 0, "lh": 1, "lw": 2, "lbu": 4, "lhu": 5}
STORES = {"sb": 0, "sh": 1, "sw": 2}


def load(name: str, rd: int, rs1: int, imm: int) -> int:
    return i_type(imm, rs1, LOADS[name], rd, 0x03)


def store(name: str, rs2: int, rs1: int, imm: int) -> int:
    return (
        (((imm >> 5) & 0x7F) << 25) | (rs2 << 20) | (rs1 << 15)
        | (STORES[name] << 12) | ((imm & 0x1F) << 7) | 0x23
    )


BRANCHES = {"beq": 0, "bne": 1, "blt": 4, "bge": 5, "bltu": 6, "bgeu": 7}


def branch(name: str, rs1: int, rs2: int, offset: int) -> int:
    return (
        (((offset >> 12) & 1) << 31) | (((offset >> 5) & 0x3F) << 25)
        | (rs2 << 20) | (rs1 << 15) | (BRANCHES[name] << 12)
        | (((offset >> 1) & 0xF) << 8) | (((offset >> 11) & 1) << 7) | 0x63
    )


def jal(rd: int, offset: int) -> int:
    return (
        (((offset >> 20) & 1) << 31) | (((offset >> 1) & 0x3FF) << 21)
        | (((offset >> 11) & 1) << 20) | (((offset >> 12) & 0xFF) << 12)
        | (rd << 7) | 0x6F
    )


def jalr(rd: int, rs1: int, imm: int) -> int:
    return i_type(imm, rs1, 0, rd, 0x67)


ECALL = 0x00000073
EBREAK = 0x00100073
