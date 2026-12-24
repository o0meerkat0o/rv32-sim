"""Two-pass assembler for base RV32I instructions.

Pass one walks the parsed statements, assigns every instruction a 4-byte slot
and records where each label lands. Pass two encodes each instruction with
the label table available, so forward and backward references both resolve.

Operand conventions:

* A ``Symbol`` in a branch or ``jal`` target position is a label, and the
  encoded offset is ``label - pc``.
* An ``Immediate`` in a branch or ``jal`` target position is the raw byte
  offset, written as it should be encoded.
* A ``Symbol`` may carry a constant offset (``buf+4``, ``end-2*N``).
* A ``Symbol`` anywhere an integer is expected stands for the label's
  absolute address. ``%hi(x)`` and ``%lo(x)`` split a value so that
  ``lui rd, %hi(x)`` followed by ``addi rd, rd, %lo(x)`` rebuilds it.

Pseudo-instructions (``li``, ``mv``, ``j``, ``ret``, ``la``, ``call`` ...) are
expanded to base instructions before addresses are assigned. Their size
depends only on the statement, never on label values, so pass one stays
simple: ``li`` takes one word for values in the 12-bit range and two otherwise,
``la``, ``call`` and ``tail`` always take two.

Sections: ``.text`` (the default) holds instructions and is loaded at ``base``.
``.data`` holds ``.byte``, ``.half``, ``.word``, ``.ascii``, ``.asciz`` /
``.string``, ``.space`` / ``.zero``, ``.fill`` and ``.align`` (a power-of-two exponent).
The data section is placed right after the text, rounded up to 4 bytes (or to
the largest ``.align`` used in it), so ``la`` can reach data labels. ``.globl``
and ``.global`` are accepted and ignored. In ``.text`` the alignment
directives pad with ``nop`` instructions.

``.equ NAME, value`` (or ``.set``) defines a numeric constant, usable in any
operand after its definition. It is substituted at parse time and takes no space.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from dataclasses import replace
from typing import Dict, List, Tuple

from rv32.asm_parse import (
    AsmError,
    Immediate,
    MemRef,
    Operand,
    Register,
    Reloc,
    Statement,
    StringLiteral,
    Symbol,
    parse_source,
)

MASK32 = 0xFFFFFFFF

R_OPS = {
    "add": (0x00, 0), "sub": (0x20, 0), "sll": (0x00, 1), "slt": (0x00, 2),
    "sltu": (0x00, 3), "xor": (0x00, 4), "srl": (0x00, 5), "sra": (0x20, 5),
    "or": (0x00, 6), "and": (0x00, 7),
}
I_OPS = {"addi": 0, "slti": 2, "sltiu": 3, "xori": 4, "ori": 6, "andi": 7}
SHIFT_OPS = {"slli": (0x00, 1), "srli": (0x00, 5), "srai": (0x20, 5)}
LOAD_OPS = {"lb": 0, "lh": 1, "lw": 2, "lbu": 4, "lhu": 5}
STORE_OPS = {"sb": 0, "sh": 1, "sw": 2}
BRANCH_OPS = {"beq": 0, "bne": 1, "blt": 4, "bge": 5, "bltu": 6, "bgeu": 7}
U_OPS = {"lui": 0x37, "auipc": 0x17}

ECALL = 0x00000073
EBREAK = 0x00100073
FENCE = 0x0FF0000F  # fence iorw, iorw
FENCE_TSO = 0x8330000F  # fence.tso: fm = 1000, pred = rw, succ = rw
_FENCE_BASE = 0x0000000F
_FENCE_BITS = {"i": 8, "o": 4, "r": 2, "w": 1}


def _fence_set(ctx: "_Context", operand: Operand) -> int:
    """Encode a fence predecessor/successor set such as ``rw`` or ``iorw``."""
    if not isinstance(operand, Symbol) or operand.addend:
        raise ctx.error(f"bad fence set {operand}")
    bits = 0
    for letter in operand.name.lower():
        if letter not in _FENCE_BITS:
            raise ctx.error(f"bad fence set {operand.name!r}: use letters from 'iorw'")
        bits |= _FENCE_BITS[letter]
    if not bits:
        raise ctx.error("empty fence set")
    return bits


@dataclass
class Program:
    """Assembler output: encoded words, load address and the symbol table."""

    base: int = 0
    words: List[int] = field(default_factory=list)
    symbols: Dict[str, int] = field(default_factory=dict)
    data_base: int = 0
    data: bytes = b""

    def text_bytes(self) -> bytes:
        """The instruction words as little-endian bytes."""
        return struct.pack(f"<{len(self.words)}I", *self.words)

    def to_bytes(self) -> bytes:
        """The whole image from ``base``: text, zero padding, then data."""
        image = self.text_bytes()
        if not self.data:
            return image
        gap = self.data_base - self.base - len(image)
        return image + bytes(gap) + self.data


# --- pseudo-instruction expansion -----------------------------------------

_ZERO = Register(0)
_RA = Register(1)
_T1 = Register(6)

# Operand-free pseudos: name -> (base op, fixed operands).
_SIMPLE_PSEUDOS = {
    "nop": ("addi", [_ZERO, _ZERO, Immediate(0)]),
    "ret": ("jalr", [_ZERO, _RA, Immediate(0)]),
}

# Branch-with-zero forms: name -> (base op, zero first?)
_BRANCH_ZERO = {
    "beqz": ("beq", False), "bnez": ("bne", False),
    "bgez": ("bge", False), "bltz": ("blt", False),
    "blez": ("bge", True), "bgtz": ("blt", True),
}
# Operand-swapped branches.
_BRANCH_SWAP = {"bgt": "blt", "ble": "bge", "bgtu": "bltu", "bleu": "bgeu"}


def _to_signed32(value: int) -> int:
    value &= MASK32
    return value - (1 << 32) if value & 0x80000000 else value


def _expand(stmt: Statement) -> List[Statement]:
    """Replace a pseudo-instruction by base instructions (others pass through)."""
    op = stmt.op
    ops = stmt.operands

    def make(new_op: str, *operands: Operand) -> Statement:
        return Statement(stmt.line, [], new_op, list(operands))

    def need(count: int) -> None:
        if len(ops) != count:
            raise AsmError(stmt.line, f"{op} takes {count} operand(s), got {len(ops)}")

    def reg(index: int) -> Register:
        operand = ops[index]
        if not isinstance(operand, Register):
            raise AsmError(stmt.line, f"expected a register, got {operand}")
        return operand

    if op in _SIMPLE_PSEUDOS:
        need(0)
        base_op, operands = _SIMPLE_PSEUDOS[op]
        return [make(base_op, *operands)]
    if op == "mv":
        need(2)
        return [make("addi", reg(0), reg(1), Immediate(0))]
    if op == "not":
        need(2)
        return [make("xori", reg(0), reg(1), Immediate(-1))]
    if op == "neg":
        need(2)
        return [make("sub", reg(0), _ZERO, reg(1))]
    if op == "seqz":
        need(2)
        return [make("sltiu", reg(0), reg(1), Immediate(1))]
    if op == "snez":
        need(2)
        return [make("sltu", reg(0), _ZERO, reg(1))]
    if op == "sltz":
        need(2)
        return [make("slt", reg(0), reg(1), _ZERO)]
    if op == "sgtz":
        need(2)
        return [make("slt", reg(0), _ZERO, reg(1))]
    if op in _BRANCH_ZERO:
        need(2)
        base_op, zero_first = _BRANCH_ZERO[op]
        pair = (_ZERO, reg(0)) if zero_first else (reg(0), _ZERO)
        return [make(base_op, *pair, ops[1])]
    if op in _BRANCH_SWAP:
        need(3)
        return [make(_BRANCH_SWAP[op], reg(1), reg(0), ops[2])]
    if op == "j":
        need(1)
        return [make("jal", _ZERO, ops[0])]
    if op == "jal" and len(ops) == 1:
        return [make("jal", _RA, ops[0])]
    if op == "jr":
        need(1)
        return [make("jalr", _ZERO, reg(0), Immediate(0))]
    if op == "jalr" and len(ops) == 1:
        return [make("jalr", _RA, reg(0), Immediate(0))]
    if op == "li":
        need(2)
        rd, value = reg(0), ops[1]
        if not isinstance(value, Immediate):
            raise AsmError(stmt.line, "li needs a numeric immediate (use la for labels)")
        if not -(1 << 31) <= value.value <= MASK32:
            raise AsmError(stmt.line, f"li value {value.value} does not fit in 32 bits")
        signed = _to_signed32(value.value)
        if -2048 <= signed <= 2047:
            return [make("addi", rd, _ZERO, Immediate(signed))]
        out = [make("lui", rd, Immediate(_hi(signed)))]
        if _lo(signed):
            out.append(make("addi", rd, rd, Immediate(_lo(signed))))
        return out
    if op == "la":
        need(2)
        if not isinstance(ops[1], Symbol):
            raise AsmError(stmt.line, "la needs a label")
        return [make("_auipc_pcrel", reg(0), ops[1]),
                make("_addi_pcrel_lo", reg(0), reg(0), ops[1])]
    if op in LOAD_OPS and len(ops) == 2 and isinstance(ops[1], Symbol):
        # lw rd, label  ->  auipc rd, hi ; lw rd, lo(rd)
        return [make("_auipc_pcrel", reg(0), ops[1]),
                make("_pcrel_mem_lo:" + op, reg(0), reg(0), ops[1])]
    if op in STORE_OPS and len(ops) == 3 and isinstance(ops[1], Symbol):
        # sw rs, label, rt  ->  auipc rt, hi ; sw rs, lo(rt)
        return [make("_auipc_pcrel", reg(2), ops[1]),
                make("_pcrel_mem_lo:" + op, reg(0), reg(2), ops[1])]
    if op in ("call", "tail"):
        need(1)
        if not isinstance(ops[0], Symbol):
            raise AsmError(stmt.line, f"{op} needs a label")
        link, scratch = (_RA, _RA) if op == "call" else (_ZERO, _T1)
        return [make("_auipc_pcrel", scratch, ops[0]),
                make("_jalr_pcrel_lo", link, scratch, ops[0])]
    return [stmt]


# --- field encoders -------------------------------------------------------

def _check_range(value: int, lo: int, hi: int, what: str) -> None:
    if not lo <= value <= hi:
        raise ValueError(f"{what} {value} out of range [{lo}, {hi}]")


def encode_r(funct7: int, rs2: int, rs1: int, funct3: int, rd: int, opcode: int) -> int:
    return (funct7 << 25) | (rs2 << 20) | (rs1 << 15) | (funct3 << 12) | (rd << 7) | opcode


def encode_i(imm: int, rs1: int, funct3: int, rd: int, opcode: int) -> int:
    _check_range(imm, -2048, 2047, "12-bit immediate")
    return ((imm & 0xFFF) << 20) | (rs1 << 15) | (funct3 << 12) | (rd << 7) | opcode


def encode_s(imm: int, rs2: int, rs1: int, funct3: int) -> int:
    _check_range(imm, -2048, 2047, "12-bit offset")
    imm &= 0xFFF
    return (
        ((imm >> 5) << 25) | (rs2 << 20) | (rs1 << 15) | (funct3 << 12)
        | ((imm & 0x1F) << 7) | 0x23
    )


def encode_b(offset: int, rs2: int, rs1: int, funct3: int) -> int:
    _check_range(offset, -4096, 4094, "branch offset")
    if offset & 1:
        raise ValueError(f"branch offset {offset} is odd")
    offset &= 0x1FFF
    return (
        (((offset >> 12) & 1) << 31) | (((offset >> 5) & 0x3F) << 25)
        | (rs2 << 20) | (rs1 << 15) | (funct3 << 12)
        | (((offset >> 1) & 0xF) << 8) | (((offset >> 11) & 1) << 7) | 0x63
    )


def encode_u(imm20: int, rd: int, opcode: int) -> int:
    _check_range(imm20, -(1 << 19), (1 << 20) - 1, "20-bit immediate")
    return ((imm20 & 0xFFFFF) << 12) | (rd << 7) | opcode


def encode_j(offset: int, rd: int) -> int:
    _check_range(offset, -(1 << 20), (1 << 20) - 2, "jump offset")
    if offset & 1:
        raise ValueError(f"jump offset {offset} is odd")
    offset &= 0x1FFFFF
    return (
        (((offset >> 20) & 1) << 31) | (((offset >> 1) & 0x3FF) << 21)
        | (((offset >> 11) & 1) << 20) | (((offset >> 12) & 0xFF) << 12)
        | (rd << 7) | 0x6F
    )


# --- operand helpers ------------------------------------------------------

def _hi(value: int) -> int:
    return ((value + 0x800) >> 12) & 0xFFFFF


def _lo(value: int) -> int:
    low = value & 0xFFF
    return low - 0x1000 if low & 0x800 else low


class _Context:
    """Per-statement view used while encoding, to raise errors with a line."""

    def __init__(self, stmt: Statement, pc: int, symbols: Dict[str, int]) -> None:
        self.stmt = stmt
        self.pc = pc
        self.symbols = symbols

    def error(self, message: str) -> AsmError:
        return AsmError(self.stmt.line, message)

    def expect(self, count: int) -> List[Operand]:
        ops = self.stmt.operands
        if len(ops) != count:
            raise self.error(
                f"{self.stmt.op} takes {count} operand(s), got {len(ops)}"
            )
        return ops

    def reg(self, op: Operand) -> int:
        if not isinstance(op, Register):
            raise self.error(f"expected a register, got {op}")
        return op.index

    def lookup(self, name: str) -> int:
        if name not in self.symbols:
            raise self.error(f"undefined label {name!r}")
        return self.symbols[name]

    def value(self, op: Operand) -> int:
        """Resolve an integer-valued operand (number, label or %hi/%lo)."""
        if isinstance(op, Immediate):
            return op.value
        if isinstance(op, Symbol):
            return self.lookup(op.name) + op.addend
        if isinstance(op, Reloc):
            inner = self.value(op.target)
            return _hi(inner) if op.kind == "hi" else _lo(inner)
        raise self.error(f"expected an immediate, got {op}")

    def target_offset(self, op: Operand) -> int:
        """Branch/jump target: a label becomes pc-relative, a number is raw."""
        if isinstance(op, Symbol):
            return self.lookup(op.name) + op.addend - self.pc
        if isinstance(op, Immediate):
            return op.value
        raise self.error(f"expected a label or offset, got {op}")

    def mem(self, op: Operand) -> tuple:
        if not isinstance(op, MemRef):
            raise self.error(f"expected offset(register), got {op}")
        return self.value(op.offset), op.base.index


def _encode(stmt: Statement, pc: int, symbols: Dict[str, int]) -> int:
    ctx = _Context(stmt, pc, symbols)
    op = stmt.op
    assert op is not None
    try:
        if op in R_OPS:
            rd, rs1, rs2 = ctx.expect(3)
            funct7, funct3 = R_OPS[op]
            return encode_r(funct7, ctx.reg(rs2), ctx.reg(rs1), funct3, ctx.reg(rd), 0x33)
        if op in I_OPS:
            rd, rs1, imm = ctx.expect(3)
            return encode_i(ctx.value(imm), ctx.reg(rs1), I_OPS[op], ctx.reg(rd), 0x13)
        if op in SHIFT_OPS:
            rd, rs1, amount = ctx.expect(3)
            shamt = ctx.value(amount)
            _check_range(shamt, 0, 31, "shift amount")
            funct7, funct3 = SHIFT_OPS[op]
            return encode_r(funct7, shamt, ctx.reg(rs1), funct3, ctx.reg(rd), 0x13)
        if op in LOAD_OPS:
            rd, ref = ctx.expect(2)
            offset, base = ctx.mem(ref)
            return encode_i(offset, base, LOAD_OPS[op], ctx.reg(rd), 0x03)
        if op in STORE_OPS:
            rs2, ref = ctx.expect(2)
            offset, base = ctx.mem(ref)
            return encode_s(offset, ctx.reg(rs2), base, STORE_OPS[op])
        if op in BRANCH_OPS:
            rs1, rs2, target = ctx.expect(3)
            return encode_b(
                ctx.target_offset(target), ctx.reg(rs2), ctx.reg(rs1), BRANCH_OPS[op]
            )
        if op in U_OPS:
            rd, imm = ctx.expect(2)
            return encode_u(ctx.value(imm), ctx.reg(rd), U_OPS[op])
        if op == "jal":
            rd, target = ctx.expect(2)
            return encode_j(ctx.target_offset(target), ctx.reg(rd))
        if op == "jalr":
            if len(stmt.operands) == 2:
                rd, ref = ctx.expect(2)
                offset, base = ctx.mem(ref)
            else:
                rd, rs1, imm = ctx.expect(3)
                offset, base = ctx.value(imm), ctx.reg(rs1)
            return encode_i(offset, base, 0, ctx.reg(rd), 0x67)
        if op == "_auipc_pcrel":
            rd, target = ctx.expect(2)
            return encode_u(_hi(ctx.target_offset(target)), ctx.reg(rd), 0x17)
        if op in ("_addi_pcrel_lo", "_jalr_pcrel_lo"):
            # Second half of a pair: the auipc sits one word earlier.
            rd, rs1, target = ctx.expect(3)
            low = _lo(ctx.lookup(target.name) + target.addend - (pc - 4))
            if op == "_addi_pcrel_lo":
                return encode_i(low, ctx.reg(rs1), 0, ctx.reg(rd), 0x13)
            return encode_i(low, ctx.reg(rs1), 0, ctx.reg(rd), 0x67)
        if op.startswith("_pcrel_mem_lo:"):
            # Second half of a global load/store: the auipc sits one word earlier.
            data_reg, base_reg, target = ctx.expect(3)
            real = op.split(":", 1)[1]
            low = _lo(ctx.lookup(target.name) + target.addend - (pc - 4))
            if real in LOAD_OPS:
                return encode_i(low, ctx.reg(base_reg), LOAD_OPS[real], ctx.reg(data_reg), 0x03)
            return encode_s(low, ctx.reg(data_reg), ctx.reg(base_reg), STORE_OPS[real])
        if op == "ecall":
            ctx.expect(0)
            return ECALL
        if op == "ebreak":
            ctx.expect(0)
            return EBREAK
        if op == "fence":
            if not ctx.stmt.operands:
                return FENCE
            pred, succ = ctx.expect(2)
            return _FENCE_BASE | (_fence_set(ctx, pred) << 24) | (_fence_set(ctx, succ) << 20)
        if op == "fence.tso":
            ctx.expect(0)
            return FENCE_TSO
    except ValueError as exc:
        raise ctx.error(str(exc)) from None
    raise ctx.error(f"unknown instruction {op!r}")


# --- data directives --------------------------------------------------------

_INT_DIRECTIVES = {".byte": (1, -(1 << 7), (1 << 8) - 1),
                   ".half": (2, -(1 << 15), (1 << 16) - 1),
                   ".word": (4, -(1 << 31), (1 << 32) - 1)}
# GNU spellings of the integer directives.
_INT_DIRECTIVES.update({".short": _INT_DIRECTIVES[".half"],
                        ".2byte": _INT_DIRECTIVES[".half"],
                        ".long": _INT_DIRECTIVES[".word"],
                        ".4byte": _INT_DIRECTIVES[".word"]})
_STRING_DIRECTIVES = {".ascii": False, ".asciz": True, ".string": True}
_IGNORED_DIRECTIVES = {".globl", ".global", ".type", ".size", ".file", ".option",
                       ".attribute", ".ident", ".local", ".weak"}
_DATA_SECTION_DIRECTIVES = {".rodata", ".bss"}


def _section_for(name: str, line: int) -> str:
    """Map a ``.section`` name to the ``text`` or ``data`` section."""
    for prefix in (".text", ".init", ".fini"):
        if name == prefix or name.startswith(prefix + "."):
            return "text"
    for prefix in (".data", ".rodata", ".bss", ".sdata", ".sbss", ".srodata"):
        if name == prefix or name.startswith(prefix + "."):
            return "data"
    raise AsmError(line, f"unsupported section {name!r}")

_DATA_DIRECTIVES = (set(_INT_DIRECTIVES) | set(_STRING_DIRECTIVES)
                    | {".space", ".skip", ".zero", ".fill", ".align", ".p2align", ".balign"})
_ALIGN_DIRECTIVES = (".align", ".p2align", ".balign")
_MAX_ALIGN_BYTES = 1 << 12


def _alignment_bytes(stmt: Statement, limit: int = _MAX_ALIGN_BYTES) -> int:
    """Alignment in bytes requested by .align/.p2align (power) or .balign (bytes)."""
    if stmt.op == ".balign":
        value = _directive_count(stmt, limit=limit)
        if value == 0 or value & (value - 1):
            raise AsmError(stmt.line, f".balign operand {value} is not a power of two")
        return value
    return 1 << _directive_count(stmt, limit=limit.bit_length() - 1)


def _directive_size(stmt: Statement, offset: int) -> int:
    """Bytes a data directive occupies when it starts at section ``offset``."""
    op, ops = stmt.op, stmt.operands
    if op in _INT_DIRECTIVES:
        if not ops:
            raise AsmError(stmt.line, f"{op} needs at least one value")
        return _INT_DIRECTIVES[op][0] * len(ops)
    if op in _STRING_DIRECTIVES:
        if not ops:
            raise AsmError(stmt.line, f"{op} needs a string")
        total = 0
        for item in ops:
            if not isinstance(item, StringLiteral):
                raise AsmError(stmt.line, f"{op} expects string literals, got {item}")
            total += len(item.value) + (1 if _STRING_DIRECTIVES[op] else 0)
        return total
    if op in _SPACE_DIRECTIVES:
        return _space_operands(stmt)[0]
    if op == ".fill":
        repeat, size, _ = _fill_operands(stmt)
        return repeat * size
    return -offset % _alignment_bytes(stmt)


_SPACE_DIRECTIVES = (".space", ".skip", ".zero")


def _space_operands(stmt: Statement) -> Tuple[int, int]:
    """(size, fill byte) of .space/.skip SIZE[, FILL]; .zero takes no fill."""
    ops = stmt.operands
    if len(ops) == 2 and stmt.op != ".zero":
        fill = ops[1]
        if not isinstance(fill, Immediate) or not -128 <= fill.value <= 255:
            raise AsmError(stmt.line, f"{stmt.op} fill value must be a number in [-128, 255]")
        size_only = replace(stmt, operands=ops[:1])
        return _directive_count(size_only), fill.value & 0xFF
    return _directive_count(stmt), 0


def _fill_operands(stmt: Statement) -> Tuple[int, int, Operand]:
    """(repeat, size, value) of ``.fill REPEAT[, SIZE[, VALUE]]``.

    SIZE defaults to 1 and VALUE to 0. SIZE is 0 to 8 bytes; the value is a
    little-endian 32-bit quantity, zero-extended when SIZE is above 4.
    """
    ops = stmt.operands
    if not 1 <= len(ops) <= 3:
        raise AsmError(stmt.line, ".fill takes REPEAT[, SIZE[, VALUE]]")
    repeat = _directive_count(replace(stmt, operands=ops[:1]))
    size = 1
    if len(ops) >= 2:
        size = _directive_count(replace(stmt, operands=ops[1:2]), limit=8)
    value = ops[2] if len(ops) == 3 else Immediate(0)
    if repeat * size > 1 << 24:
        raise AsmError(stmt.line, f".fill of {repeat * size} bytes is too large")
    return repeat, size, value


def _directive_count(stmt: Statement, limit: int = 1 << 24) -> int:
    ops = stmt.operands
    if len(ops) != 1 or not isinstance(ops[0], Immediate):
        raise AsmError(stmt.line, f"{stmt.op} takes one numeric operand")
    if not 0 <= ops[0].value <= limit:
        raise AsmError(stmt.line, f"{stmt.op} operand {ops[0].value} out of range [0, {limit}]")
    return ops[0].value


def _emit_directive(stmt: Statement, offset: int, symbols: Dict[str, int]) -> bytes:
    """Bytes produced by a data directive (labels are already resolved)."""
    op = stmt.op
    ctx = _Context(stmt, 0, symbols)
    if op in _INT_DIRECTIVES:
        width, lo, hi = _INT_DIRECTIVES[op]
        out = bytearray()
        for item in stmt.operands:
            value = ctx.value(item)
            if not lo <= value <= hi:
                raise ctx.error(f"{op} value {value} out of range [{lo}, {hi}]")
            out += (value & ((1 << (8 * width)) - 1)).to_bytes(width, "little")
        return bytes(out)
    if op in _STRING_DIRECTIVES:
        tail = b"\0" if _STRING_DIRECTIVES[op] else b""
        return b"".join(item.value + tail for item in stmt.operands)
    if op in _SPACE_DIRECTIVES:
        size, fill = _space_operands(stmt)
        return bytes([fill]) * size
    if op == ".fill":
        repeat, size, item = _fill_operands(stmt)
        value = ctx.value(item)
        width = min(size, 4)
        lo, hi = (-(1 << (8 * width - 1)), (1 << (8 * width)) - 1) if width else (0, 0)
        if not lo <= value <= hi:
            raise ctx.error(f".fill value {value} does not fit in {width} bytes")
        unit = (value & ((1 << (8 * width)) - 1)).to_bytes(width, "little")
        return (unit + bytes(size - width)) * repeat
    return bytes(_directive_size(stmt, offset))  # alignment


def _align_up(value: int, alignment: int) -> int:
    return -(-value // alignment) * alignment


def assemble_statements(statements: List[Statement], base: int = 0) -> Program:
    """Run both passes over already-parsed statements."""
    if base < 0 or base > MASK32 or base % 4:
        raise ValueError(f"base address {base:#x} must be 4-byte aligned and 32-bit")

    # Pass one: assign section offsets. Labels are recorded as
    # (section, offset) because the data base is only known once the text
    # size is.
    section = "text"
    text_size = 0
    data_size = 0
    data_align = 4
    pending: Dict[str, tuple] = {}
    text_items: List[tuple] = []   # (statement, text offset)
    data_items: List[tuple] = []   # (statement, data offset)
    for original in statements:
        stmt = original
        for label in stmt.labels:
            if label in pending:
                raise AsmError(stmt.line, f"duplicate label {label!r}")
            pending[label] = (section, text_size if section == "text" else data_size)
        op = stmt.op
        if op is None or op in _IGNORED_DIRECTIVES:
            continue
        if op in (".text", ".data") or op in _DATA_SECTION_DIRECTIVES:
            if stmt.operands:
                raise AsmError(stmt.line, f"{op} takes no operands")
            section = "text" if op == ".text" else "data"
            continue
        if op == ".section":
            section = _section_for(stmt.operands[0].name, stmt.line)
            continue
        if op in _DATA_DIRECTIVES:
            if section != "data":
                if op in _ALIGN_DIRECTIVES:
                    # Pad code with nops up to the requested boundary; the
                    # base and every instruction are 4-byte aligned, so
                    # alignments of 4 or less need nothing.
                    gap = -(base + text_size) % _alignment_bytes(stmt)
                    for _ in range(gap // 4):
                        text_items.append((Statement(stmt.line, [], "addi", [_ZERO, _ZERO, Immediate(0)]),
                                           base + text_size))
                        text_size += 4
                    continue
                raise AsmError(stmt.line, f"{op} is only allowed in the .data section")
            if op in _ALIGN_DIRECTIVES:
                data_align = max(data_align, _alignment_bytes(stmt))
            size = _directive_size(stmt, data_size)
            data_items.append((stmt, data_size))
            data_size += size
            continue
        if op.startswith("."):
            raise AsmError(stmt.line, f"unknown directive {op}")
        if section != "text":
            raise AsmError(stmt.line, "instructions are only allowed in the .text section")
        for piece in _expand(stmt):
            text_items.append((piece, base + text_size))
            text_size += 4
        if base + text_size > MASK32 + 1:
            raise AsmError(stmt.line, "program does not fit in 32-bit address space")

    data_base = _align_up(base + text_size, data_align)
    if data_base + data_size > MASK32 + 1:
        raise AsmError(statements[-1].line, "program does not fit in 32-bit address space")
    symbols = {
        name: (base + offset if sec == "text" else data_base + offset)
        for name, (sec, offset) in pending.items()
    }

    # Pass two: encode instructions and emit data.
    words = [_encode(stmt, pc, symbols) for stmt, pc in text_items]
    data = b"".join(_emit_directive(stmt, offset, symbols) for stmt, offset in data_items)
    return Program(base=base, words=words, symbols=symbols,
                   data_base=data_base, data=data)


def assemble(source: str, base: int = 0) -> Program:
    """Assemble RV32I source text loaded at ``base``."""
    return assemble_statements(parse_source(source), base)
