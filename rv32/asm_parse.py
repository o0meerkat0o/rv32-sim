"""Tokenizer and parser for RV32I assembly source.

``parse_source`` turns text into a list of ``Statement`` objects. It does not
resolve labels or encode anything; that is left to later assembler passes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple, Union

from rv32.regfile import ABI_NAMES


class AsmError(Exception):
    """A syntax error in assembly source, tagged with its 1-based line."""

    def __init__(self, line: int, message: str) -> None:
        super().__init__(f"line {line}: {message}")
        self.line = line
        self.message = message


@dataclass(frozen=True)
class Register:
    index: int


@dataclass(frozen=True)
class Immediate:
    value: int


@dataclass(frozen=True)
class Symbol:
    """A label reference, optionally with a constant offset (``buf+4``)."""

    name: str
    addend: int = 0


@dataclass(frozen=True)
class Expr:
    """An unevaluated constant expression such as ``COUNT * 4 + 1``.

    Evaluated by ``resolve_constants`` once every ``.equ`` constant is known;
    no ``Expr`` remains in the statements after ``parse_source``.
    """

    text: str
    line: int = 0


@dataclass(frozen=True)
class StringLiteral:
    value: bytes


@dataclass(frozen=True)
class Reloc:
    """``%hi(x)`` or ``%lo(x)`` where x is a symbol or an integer."""

    kind: str
    target: Union[Symbol, Immediate, Expr]


@dataclass(frozen=True)
class MemRef:
    """``offset(base)``; the offset defaults to ``Immediate(0)``."""

    offset: Union[Immediate, Symbol, Reloc, Expr]
    base: Register


Operand = Union[Register, Immediate, Symbol, Expr, StringLiteral, Reloc, MemRef]


@dataclass
class Statement:
    line: int
    labels: List[str] = field(default_factory=list)
    op: Optional[str] = None  # lower-case mnemonic or directive (with its dot)
    operands: List[Operand] = field(default_factory=list)


_REGISTERS = {name: i for i, name in enumerate(ABI_NAMES)}
_REGISTERS["fp"] = 8
_REGISTERS.update({f"x{i}": i for i in range(32)})

_IDENT = r"[A-Za-z_.$][A-Za-z0-9_.$]*"
_IDENT_RE = re.compile(_IDENT + r"\Z")
_LABEL_RE = re.compile(r"\s*(" + _IDENT + r"|[0-9]+)\s*:")
_LOCAL_REF_RE = re.compile(r"([0-9]+)([fb])\Z")
_INT_RE = re.compile(r"[+-]?(0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|[0-9][0-9_]*)\Z")
_MEM_RE = re.compile(r"(.*)\(\s*([^()]*?)\s*\)\Z")
_RELOC_RE = re.compile(r"%(hi|lo)\(\s*([^()]*?)\s*\)\Z")
_SIMPLE_ESCAPES = {"n": 10, "t": 9, "r": 13, "\\": 92, '"': 34, "'": 39}


def strip_comment(text: str) -> str:
    """Remove a trailing ``#`` or ``;`` comment, ignoring quoted text."""
    quote: Optional[str] = None
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch in "#;":
            return text[:i]
        i += 1
    return text


def split_operands(text: str, line: int = 0) -> List[str]:
    """Split on commas that are outside quotes and parentheses."""
    parts: List[str] = []
    depth = 0
    quote: Optional[str] = None
    current: List[str] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            current.append(ch)
            if ch == "\\" and i + 1 < len(text):
                i += 1
                current.append(text[i])
            elif ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            current.append(ch)
        elif ch == "(":
            depth += 1
            current.append(ch)
        elif ch == ")":
            depth -= 1
            if depth < 0:
                raise AsmError(line, "unbalanced ')'")
            current.append(ch)
        elif ch == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
        i += 1
    if quote:
        raise AsmError(line, "unterminated string or character literal")
    if depth:
        raise AsmError(line, "unbalanced '('")
    last = "".join(current).strip()
    if parts or last:
        parts.append(last)
    if any(p == "" for p in parts):
        raise AsmError(line, "empty operand")
    return parts


def _has_unescaped_quote(body: str, quote: str) -> bool:
    """True if ``body`` contains ``quote`` not preceded by a backslash escape."""
    i = 0
    while i < len(body):
        if body[i] == "\\":
            i += 2
            continue
        if body[i] == quote:
            return True
        i += 1
    return False


def _unescape(body: str, line: int) -> bytes:
    out = bytearray()
    i = 0
    while i < len(body):
        ch = body[i]
        if ch != "\\":
            out += ch.encode("utf-8")
            i += 1
            continue
        i += 1
        if i >= len(body):
            raise AsmError(line, "dangling backslash in literal")
        esc = body[i]
        if esc in _SIMPLE_ESCAPES:
            out.append(_SIMPLE_ESCAPES[esc])
            i += 1
        elif esc in "01234567":
            # Up to three octal digits, as in GNU as; the value wraps to a byte.
            match = re.match(r"[0-7]{1,3}", body[i:])
            assert match is not None
            out.append(int(match.group(), 8) & 0xFF)
            i += len(match.group())
        elif esc == "x":
            digits = body[i + 1 : i + 3]
            if len(digits) != 2 or not re.fullmatch(r"[0-9a-fA-F]{2}", digits):
                raise AsmError(line, "bad \\x escape")
            out.append(int(digits, 16))
            i += 3
        else:
            raise AsmError(line, f"unknown escape '\\{esc}'")
    return bytes(out)

_EXPR_TOKEN_RE = re.compile(
    r"\s*(?:(?P<num>0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|[0-9][0-9_]*)"
    r"|(?P<chr>'(?:\\.|[^\\'])')"
    r"|(?P<name>" + _IDENT + r")"
    r"|(?P<op><<|>>|[-+*/%&|^~()]))"
)
_BINARY_LEVELS = (("|",), ("^",), ("&",), ("<<", ">>"), ("+", "-"), ("*", "/", "%"))


def _tokenize_expr(text: str, line: int) -> List[Tuple[str, str]]:
    tokens: List[Tuple[str, str]] = []
    pos = 0
    while pos < len(text):
        if not text[pos:].strip():
            break
        m = _EXPR_TOKEN_RE.match(text, pos)
        if not m:
            raise AsmError(line, f"cannot parse operand {text.strip()!r}")
        kind = m.lastgroup or ""
        tokens.append((kind, m.group(kind)))
        pos = m.end()
    return tokens


class _AnyName(dict):
    """Stand-in constants table that knows every name, to check syntax only."""

    def __contains__(self, key: object) -> bool:
        return True

    def __missing__(self, key: str) -> int:
        return 1


def _looks_like_expr(text: str, line: int) -> bool:
    """True if ``text`` is made only of expression tokens, with an operator."""
    try:
        tokens = _tokenize_expr(text, line)
        if not any(kind == "op" for kind, _ in tokens):
            return False
        evaluate_expr(text, _AnyName(), line)
    except AsmError as err:
        # Arithmetic errors are reported later with the real values.
        return "division by zero" in err.message or "shift count" in err.message
    return True


def evaluate_expr(text: str, constants: dict, line: int = 0) -> int:
    """Evaluate a constant expression with C-like precedence.

    Supports ``+ - * / % << >> & | ^ ~``, unary ``+``/``-``, parentheses,
    numbers, character literals and ``.equ`` constants. Division and modulo
    truncate towards zero. The result is an unbounded integer; range checks
    happen where the value is used.
    """
    tokens = _tokenize_expr(text, line)
    pos = 0
    shown = text.strip()

    def peek() -> Tuple[str, str]:
        return tokens[pos] if pos < len(tokens) else ("end", "")

    def take() -> Tuple[str, str]:
        nonlocal pos
        tok = peek()
        pos += 1
        return tok

    def binary(level: int) -> int:
        if level == len(_BINARY_LEVELS):
            return unary()
        value = binary(level + 1)
        while peek()[0] == "op" and peek()[1] in _BINARY_LEVELS[level]:
            op = take()[1]
            rhs = binary(level + 1)
            if op == "|":
                value |= rhs
            elif op == "^":
                value ^= rhs
            elif op == "&":
                value &= rhs
            elif op in ("<<", ">>"):
                if rhs < 0 or rhs > 64:
                    raise AsmError(line, f"shift count out of range in {shown!r}")
                value = value << rhs if op == "<<" else value >> rhs
            elif op == "+":
                value += rhs
            elif op == "-":
                value -= rhs
            elif op == "*":
                value *= rhs
            else:
                if rhs == 0:
                    raise AsmError(line, f"division by zero in {shown!r}")
                quotient = abs(value) // abs(rhs)
                if (value < 0) != (rhs < 0):
                    quotient = -quotient
                value = quotient if op == "/" else value - quotient * rhs
        return value

    def unary() -> int:
        kind, tok = take()
        if kind == "num":
            return int(tok.replace("_", ""), 0)
        if kind == "chr":
            data = _unescape(tok[1:-1], line)
            if len(data) != 1:
                raise AsmError(line, "character literal must be one byte")
            return data[0]
        if kind == "name":
            if tok not in constants:
                raise AsmError(
                    line, f"{tok!r} is not a constant defined earlier with .equ/.set")
            return constants[tok]
        if kind == "op" and tok in ("+", "-", "~"):
            value = unary()
            return -value if tok == "-" else ~value if tok == "~" else value
        if kind == "op" and tok == "(":
            value = binary(0)
            if take() != ("op", ")"):
                raise AsmError(line, f"expected ')' in {shown!r}")
            return value
        raise AsmError(line, f"bad expression {shown!r}")

    value = binary(0)
    if pos != len(tokens):
        raise AsmError(line, f"bad expression {shown!r}")
    return value


def parse_operand(text: str, line: int = 0) -> Operand:
    """Parse a single operand."""
    text = text.strip()
    if not text:
        raise AsmError(line, "empty operand")
    if text[0] == '"':
        if len(text) < 2 or text[-1] != '"':
            raise AsmError(line, "unterminated string literal")
        if _has_unescaped_quote(text[1:-1], '"'):
            raise AsmError(line, "unexpected text after string literal")
        return StringLiteral(_unescape(text[1:-1], line))
    if text[0] == "'":
        if len(text) < 3 or text[-1] != "'":
            if _looks_like_expr(text, line):
                return Expr(text, line)
            raise AsmError(line, "bad character literal")
        data = _unescape(text[1:-1], line)
        if len(data) != 1:
            raise AsmError(line, "character literal must be one byte")
        return Immediate(data[0])
    if text.lower() in _REGISTERS:
        return Register(_REGISTERS[text.lower()])
    if _INT_RE.match(text):
        return Immediate(int(text.replace("_", ""), 0))
    reloc = _RELOC_RE.match(text)
    if reloc:
        inner = parse_operand(reloc.group(2), line)
        if not isinstance(inner, (Symbol, Immediate, Expr)):
            raise AsmError(line, f"%{reloc.group(1)} needs a symbol or integer")
        return Reloc(reloc.group(1), inner)
    mem = _MEM_RE.match(text)
    if mem:
        base_text = mem.group(2).strip().lower()
        if base_text in _REGISTERS:
            offset_text = mem.group(1).strip()
            offset = parse_operand(offset_text, line) if offset_text else Immediate(0)
            if not isinstance(offset, (Immediate, Symbol, Reloc, Expr)):
                raise AsmError(line, f"bad memory offset: {offset_text!r}")
            return MemRef(offset, Register(_REGISTERS[base_text]))
        if not _looks_like_expr(text, line):
            raise AsmError(line, f"expected a register inside parentheses: {text!r}")
    if _LOCAL_REF_RE.match(text):
        return Symbol(text)  # numeric local label reference, resolved by parse_source
    if _IDENT_RE.match(text):
        return Symbol(text)
    if _looks_like_expr(text, line):
        return Expr(text, line)
    raise AsmError(line, f"cannot parse operand {text!r}")


# Directives whose operands are only meaningful to a linker or debugger.
METADATA_DIRECTIVES = frozenset({".section", ".type", ".size", ".file", ".option",
                                 ".attribute", ".ident", ".local", ".weak"})


def parse_line(text: str, line: int = 1) -> Optional[Statement]:
    """Parse one source line; returns None if it holds nothing."""
    rest = strip_comment(text)
    labels: List[str] = []
    while True:
        m = _LABEL_RE.match(rest)
        if not m:
            break
        labels.append(m.group(1))
        rest = rest[m.end():]
    rest = rest.strip()
    if not rest:
        return Statement(line, labels) if labels else None
    pieces = rest.split(None, 1)
    op = pieces[0].lower()
    if not _IDENT_RE.match(pieces[0]):
        raise AsmError(line, f"bad mnemonic {pieces[0]!r}")
    operand_texts = split_operands(pieces[1], line) if len(pieces) > 1 else []
    if op in METADATA_DIRECTIVES:
        # Compiler bookkeeping (``@function``, ``.-name``, flag strings) is
        # not parsed as operands. ``.section`` keeps just its section name.
        operands: List[Operand] = []
        if op == ".section":
            if not operand_texts or not _IDENT_RE.match(operand_texts[0]):
                raise AsmError(line, ".section needs a section name")
            operands = [Symbol(operand_texts[0])]
        return Statement(line, labels, op, operands)
    operands = [parse_operand(t, line) for t in operand_texts]
    return Statement(line, labels, op, operands)


def _rewrite_symbols(operand: Operand, rename: Callable[[str], str]) -> Operand:
    """Return ``operand`` with every ``Symbol`` name passed through ``rename``."""
    if isinstance(operand, Symbol):
        return Symbol(rename(operand.name), operand.addend)
    if isinstance(operand, Reloc):
        return Reloc(operand.kind, _rewrite_symbols(operand.target, rename))  # type: ignore[arg-type]
    if isinstance(operand, MemRef):
        return MemRef(_rewrite_symbols(operand.offset, rename), operand.base)  # type: ignore[arg-type]
    return operand


def resolve_local_labels(statements: List[Statement]) -> None:
    """Give numeric local labels (``1:`` with ``1f`` / ``1b``) unique names.

    Each definition of ``N:`` becomes ``N$k`` (k counts definitions of N, from
    1). A name starting with a digit cannot be written as an ordinary label, so
    the generated names never collide. ``Nb`` refers to the closest definition
    at or before the referencing statement, ``Nf`` to the closest one after it.
    """
    defined: dict = {}
    forward: List[Tuple[int, str, int]] = []  # (line, name, wanted definition index)
    for stmt in statements:
        renamed: List[str] = []
        for label in stmt.labels:
            if label.isdigit():
                defined[label] = defined.get(label, 0) + 1
                label = f"{label}${defined[label]}"
            renamed.append(label)
        stmt.labels = renamed

        def rename(name: str, line: int = stmt.line) -> str:
            m = _LOCAL_REF_RE.match(name)
            if not m:
                return name
            number, direction = m.group(1), m.group(2)
            count = defined.get(number, 0)
            if direction == "b":
                if count == 0:
                    raise AsmError(line, f"undefined local label {name!r}")
                return f"{number}${count}"
            forward.append((line, name, count + 1))
            return f"{number}${count + 1}"

        stmt.operands = [_rewrite_symbols(o, rename) for o in stmt.operands]
    for line, name, wanted in forward:
        if defined.get(name[:-1], 0) < wanted:
            raise AsmError(line, f"undefined local label {name!r}")


_SYMBOL_OFFSET_RE = re.compile(r"\s*(" + _IDENT + r")\s*([+-])(.*)\Z", re.S)


_OFFSET_FIRST_RE = re.compile(r"(.+)\+\s*(" + _IDENT + r")\s*\Z", re.S)
_LOWER_THAN_ADD = set("<>&|^")


def _top_level_lower_precedence(text: str) -> bool:
    """True if ``text`` has a shift/bitwise operator outside parentheses."""
    depth = 0
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and ch in _LOWER_THAN_ADD:
            return True
    return False


def _symbol_offset(expr: Expr, constants: dict) -> Optional[Symbol]:
    """Parse ``label + constant-expression`` (or ``label - ...``), else None.

    ``constant + label`` is accepted too. The label must not be an ``.equ``
    constant. The offset is evaluated now,
    so only constants and numbers may appear in it; the label's address is
    added by the assembler once labels are placed.
    """
    first = _OFFSET_FIRST_RE.match(expr.text)
    if (first and first.group(2) not in constants
            and first.group(2).lower() not in _REGISTERS
            and not _SYMBOL_OFFSET_RE.match(expr.text)
            and not _top_level_lower_precedence(first.group(1))):
        offset = evaluate_expr("(" + first.group(1) + ")", constants, expr.line)
        return Symbol(first.group(2), offset)
    m = _SYMBOL_OFFSET_RE.match(expr.text)
    if not m or m.group(1) in constants or m.group(1).lower() in _REGISTERS:
        return None
    offset = evaluate_expr("(" + m.group(3) + ")", constants, expr.line)
    return Symbol(m.group(1), offset if m.group(2) == "+" else -offset)


def _substitute_constants(operand: Operand, constants: dict) -> Operand:
    if isinstance(operand, Expr):
        symbol = _symbol_offset(operand, constants)
        if symbol is not None:
            return symbol
        return Immediate(evaluate_expr(operand.text, constants, operand.line))
    if (isinstance(operand, Symbol) and operand.name in constants
            and not operand.addend):
        return Immediate(constants[operand.name])
    if isinstance(operand, Reloc):
        return Reloc(operand.kind, _substitute_constants(operand.target, constants))  # type: ignore[arg-type]
    if isinstance(operand, MemRef):
        return MemRef(_substitute_constants(operand.offset, constants), operand.base)  # type: ignore[arg-type]
    return operand


def resolve_constants(statements: List[Statement]) -> None:
    """Handle ``.equ NAME, value`` and ``.set NAME, value``.

    The value must be a number or an earlier constant. Constants are replaced
    by their value in every later operand, so they work anywhere a number does
    (``li``, ``addi``, ``.word``, ``%lo(...)``, ``offset(reg)``). The directive
    itself is removed; any labels on its line stay attached to the next
    statement's position. A constant must be defined before it is used, and
    cannot be redefined or share a name with a label.
    """
    constants: dict = {}
    labels: set = set()
    for stmt in statements:
        labels.update(stmt.labels)
        stmt.operands = [_substitute_constants(o, constants) for o in stmt.operands]
        if stmt.op not in (".equ", ".set"):
            continue
        ops = stmt.operands
        if (len(ops) != 2 or not isinstance(ops[0], Symbol)
                or not isinstance(ops[1], Immediate)):
            raise AsmError(stmt.line, f"{stmt.op} expects a name and a numeric value")
        name = ops[0].name
        if name in constants or name in labels:
            raise AsmError(stmt.line, f"symbol {name!r} is already defined")
        constants[name] = ops[1].value
        stmt.op = None
        stmt.operands = []
    for stmt in statements:
        for label in stmt.labels:
            if label in constants:
                raise AsmError(stmt.line, f"symbol {label!r} is already defined")


def parse_source(source: str) -> List[Statement]:
    """Parse a whole program into statements, in source order."""
    statements: List[Statement] = []
    for number, text in enumerate(source.splitlines(), start=1):
        stmt = parse_line(text, number)
        if stmt is not None:
            statements.append(stmt)
    resolve_local_labels(statements)
    resolve_constants(statements)
    return statements
