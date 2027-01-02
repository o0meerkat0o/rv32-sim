"""Single-step RV32I execution core."""

from __future__ import annotations

from rv32.decode import MASK32, extract_fields, imm_b, imm_i, imm_j, imm_s, imm_u
from rv32.memory import Memory
from rv32.regfile import RegisterFile
from rv32.timing import UNIT_MODEL, CycleModel, Stats, classify


class IllegalInstruction(Exception):
    """Raised when the fetched word is not a valid RV32I instruction."""

    def __init__(self, word: int, pc: int) -> None:
        super().__init__(f"illegal instruction {word:#010x} at pc={pc:#x}")
        self.word = word
        self.pc = pc


class MisalignedAccess(Exception):
    """Raised when a load or store address is not a multiple of its width."""

    def __init__(self, addr: int, size: int) -> None:
        super().__init__(f"misaligned {size}-byte access at {addr:#010x}")
        self.addr = addr
        self.size = size


class Halted(Exception):
    """Raised when `step` is called on a CPU that has already halted."""


class UnsupportedSyscall(Exception):
    """Raised for an ECALL whose syscall number (a7) is not implemented."""

    def __init__(self, number: int, pc: int) -> None:
        super().__init__(f"unsupported ecall {number} at pc={pc:#x}")
        self.number = number
        self.pc = pc


# ECALL with a7 == SYS_EXIT halts the CPU; a0 is the exit code.
SYS_EXIT = 93
# exit_group (a7 == 94) is what C runtimes call on Linux; here it behaves as exit.
SYS_EXIT_GROUP = 94
# ECALL with a7 == SYS_WRITE is write(fd, buf, count): a0 = fd, a1 = address,
# a2 = byte count. It returns the count in a0, or -EBADF for an unknown fd.
SYS_WRITE = 64
FD_STDOUT = 1
FD_STDERR = 2
_EBADF = 9
# ECALL with a7 == SYS_READ is read(fd, buf, count): a0 = fd, a1 = address,
# a2 = maximum byte count. Only fd 0 (stdin) is readable. It returns the number
# of bytes copied (0 at end of input) in a0, or -EBADF for any other fd.
SYS_READ = 63
FD_STDIN = 0
# ECALL with a7 == SYS_BRK is brk(addr), Linux style: a0 = requested program
# break, or 0 to query. It returns the (possibly unchanged) break in a0; a
# request below the heap start or beyond the end of memory is refused by
# returning the current break. Nothing is zeroed when the break moves.
SYS_BRK = 214


class InstructionAddressMisaligned(Exception):
    """Raised when the pc, or a taken branch or jump target, is not 4-byte aligned."""

    def __init__(self, target: int, pc: int) -> None:
        super().__init__(f"misaligned jump target {target:#010x} at pc={pc:#x}")
        self.target = target
        self.pc = pc


# funct3 -> (width in bytes, sign-extend)
_LOAD_KINDS = {0: (1, True), 1: (2, True), 2: (4, False), 4: (1, False), 5: (2, False)}
# funct3 -> width in bytes
_STORE_WIDTHS = {0: 1, 1: 2, 2: 4}


def _branch_taken(funct3: int, a: int, b: int) -> bool | None:
    """Evaluate a branch condition on unsigned operands; None if funct3 is reserved."""
    if funct3 == 0:
        return a == b
    if funct3 == 1:
        return a != b
    if funct3 == 4:
        return _signed(a) < _signed(b)
    if funct3 == 5:
        return _signed(a) >= _signed(b)
    if funct3 == 6:
        return a < b
    if funct3 == 7:
        return a >= b
    return None


def _signed(value: int) -> int:
    """Reinterpret a 32-bit unsigned value as two's-complement signed."""
    return value - (1 << 32) if value & 0x80000000 else value


def _alu(funct3: int, funct7: int, a: int, b: int, *, immediate: bool) -> int | None:
    """Compute an OP / OP-IMM result from unsigned 32-bit operands.

    Returns None for encodings that do not exist. For the immediate form,
    `b` is the immediate masked to 32 bits and only funct7 bit 5 matters for
    right shifts (SUB has no immediate form).
    """
    if funct3 == 0:
        if immediate or funct7 == 0x00:
            return (a + b) & MASK32
        if funct7 == 0x20:
            return (a - b) & MASK32
        return None
    if funct3 == 1:  # SLL / SLLI: shift amount is the low 5 bits
        return (a << (b & 31)) & MASK32 if funct7 == 0x00 else None
    if funct3 == 2:  # SLT / SLTI
        return int(_signed(a) < _signed(b)) if immediate or funct7 == 0 else None
    if funct3 == 3:  # SLTU / SLTIU: immediate is sign-extended, then compared unsigned
        return int(a < b) if immediate or funct7 == 0 else None
    if funct3 == 4:
        return a ^ b if immediate or funct7 == 0 else None
    if funct3 == 5:
        if funct7 == 0x00:
            return a >> (b & 31)
        if funct7 == 0x20:
            return (_signed(a) >> (b & 31)) & MASK32
        return None
    if funct3 == 6:
        return a | b if immediate or funct7 == 0 else None
    return a & b if immediate or funct7 == 0 else None


class CPU:
    """Architectural state plus a `step` that executes one instruction."""

    def __init__(
        self,
        memory: Memory | None = None,
        pc: int = 0,
        cycle_model: CycleModel | None = None,
        stdin: bytes = b"",
        heap_start: int = 0,
    ) -> None:
        self.cycle_model = cycle_model if cycle_model is not None else UNIT_MODEL
        self.stats = Stats()
        self.memory = memory if memory is not None else Memory()
        self.regs = RegisterFile()
        self.pc = pc
        self.halted = False
        self.exit_code: int | None = None  # set by ECALL exit; None after EBREAK
        # Input for the read syscall and how much of it has been consumed.
        self.stdin = bytes(stdin)
        self.stdin_pos = 0
        # Program break for the brk syscall; it never moves below heap_start.
        self.heap_start = heap_start
        self.brk = heap_start
        # Bytes written by the write syscall, keyed by file descriptor.
        self.output: dict[int, bytearray] = {FD_STDOUT: bytearray(), FD_STDERR: bytearray()}

    @staticmethod
    def _check_alignment(addr: int, size: int) -> None:
        if addr % size:
            raise MisalignedAccess(addr, size)

    def _jump_target(self, target: int) -> int:
        """Wrap a control-transfer target to 32 bits and check 4-byte alignment."""
        target &= MASK32
        if target & 3:
            raise InstructionAddressMisaligned(target, self.pc)
        return target

    def step(self) -> None:
        """Fetch, decode and execute the instruction at pc.

        ECALL (a7 == 93) and EBREAK halt the CPU and leave pc pointing at the
        halting instruction. Stepping a halted CPU raises `Halted`.
        """
        if self.halted:
            raise Halted()
        if self.pc & 3:
            # Without the C extension every instruction is 4-byte aligned, so
            # a misaligned pc faults before anything is fetched.
            raise InstructionAddressMisaligned(self.pc, self.pc)
        word = self.memory.load(self.pc, 4)
        f = extract_fields(word)
        next_pc = (self.pc + 4) & MASK32
        op = f.opcode
        branch_taken = False

        if op == 0x33:  # register-register
            result = _alu(
                f.funct3, f.funct7,
                self.regs.read(f.rs1), self.regs.read(f.rs2),
                immediate=False,
            )
            if result is None:
                raise IllegalInstruction(word, self.pc)
            self.regs.write(f.rd, result)
        elif op == 0x13:  # register-immediate
            # For shifts the "immediate" is shamt = word[24:20]; funct7 selects
            # logical/arithmetic. For everything else funct7 is part of imm.
            funct7 = f.funct7 if f.funct3 in (1, 5) else 0
            result = _alu(
                f.funct3, funct7,
                self.regs.read(f.rs1), imm_i(word) & MASK32,
                immediate=True,
            )
            if result is None:
                raise IllegalInstruction(word, self.pc)
            self.regs.write(f.rd, result)
        elif op == 0x03:  # loads
            if f.funct3 not in _LOAD_KINDS:
                raise IllegalInstruction(word, self.pc)
            size, signed = _LOAD_KINDS[f.funct3]
            addr = (self.regs.read(f.rs1) + imm_i(word)) & MASK32
            self._check_alignment(addr, size)
            # Sign extension happens in Memory.load; mask back to 32 bits.
            self.regs.write(f.rd, self.memory.load(addr, size, signed=signed) & MASK32)
        elif op == 0x23:  # stores
            if f.funct3 not in _STORE_WIDTHS:
                raise IllegalInstruction(word, self.pc)
            size = _STORE_WIDTHS[f.funct3]
            addr = (self.regs.read(f.rs1) + imm_s(word)) & MASK32
            self._check_alignment(addr, size)
            self.memory.store(addr, size, self.regs.read(f.rs2))
        elif op == 0x37:  # LUI
            self.regs.write(f.rd, imm_u(word) & MASK32)
        elif op == 0x17:  # AUIPC
            self.regs.write(f.rd, (self.pc + imm_u(word)) & MASK32)
        elif op == 0x63:  # branches
            taken = _branch_taken(f.funct3, self.regs.read(f.rs1), self.regs.read(f.rs2))
            if taken is None:
                raise IllegalInstruction(word, self.pc)
            if taken:
                branch_taken = True
                next_pc = self._jump_target(self.pc + imm_b(word))
        elif op == 0x6F:  # JAL
            target = self._jump_target(self.pc + imm_j(word))
            self.regs.write(f.rd, next_pc)
            next_pc = target
        elif op == 0x67:  # JALR
            if f.funct3 != 0:
                raise IllegalInstruction(word, self.pc)
            # Read rs1 before writing rd: they may be the same register.
            target = self._jump_target((self.regs.read(f.rs1) + imm_i(word)) & ~1)
            self.regs.write(f.rd, next_pc)
            next_pc = target
        elif op == 0x0F:  # MISC-MEM
            # FENCE orders memory accesses between harts and devices; with one
            # hart and in-order memory it changes nothing. The pred/succ/fm
            # bits and the reserved rd/rs1 fields are ignored, as the spec
            # requires. funct3 = 1 is FENCE.I (Zifencei), not part of RV32I.
            if f.funct3 != 0:
                raise IllegalInstruction(word, self.pc)
        elif op == 0x73:  # SYSTEM: only ECALL and EBREAK exist in base RV32I
            if word == 0x00000073:
                number = self.regs.read(17)
                if number == SYS_WRITE:
                    self._sys_write()
                    self.pc = next_pc
                    self._retire(op, False)
                    return
                if number == SYS_READ:
                    self._sys_read()
                    self.pc = next_pc
                    self._retire(op, False)
                    return
                if number == SYS_BRK:
                    self._sys_brk()
                    self.pc = next_pc
                    self._retire(op, False)
                    return
                if number not in (SYS_EXIT, SYS_EXIT_GROUP):
                    raise UnsupportedSyscall(number, self.pc)
                self.exit_code = self.regs.read(10)
            elif word == 0x00100073:
                self.exit_code = None
            else:
                raise IllegalInstruction(word, self.pc)
            self.halted = True
            self._retire(op, False)
            return
        else:
            raise IllegalInstruction(word, self.pc)

        self.pc = next_pc
        self._retire(op, branch_taken)

    def _sys_write(self) -> None:
        """Handle ECALL write: append memory bytes to the fd's buffer, return count in a0."""
        fd = self.regs.read(10)
        addr = self.regs.read(11)
        count = self.regs.read(12)
        if fd not in self.output:
            self.regs.write(10, -_EBADF)
            return
        # Read first so an out-of-range buffer faults without partial output.
        data = self.memory.read_bytes(addr, count)
        self.output[fd].extend(data)
        self.regs.write(10, count)

    def _sys_brk(self) -> None:
        """Handle ECALL brk: move the program break if the request is valid, return it in a0."""
        requested = self.regs.read(10)
        if self.heap_start <= requested <= self.memory.size:
            self.brk = requested
        self.regs.write(10, self.brk)

    def _sys_read(self) -> None:
        """Handle ECALL read: copy pending stdin bytes to memory, return the count in a0."""
        fd = self.regs.read(10)
        addr = self.regs.read(11)
        count = self.regs.read(12)
        if fd != FD_STDIN:
            self.regs.write(10, -_EBADF)
            return
        data = self.stdin[self.stdin_pos:self.stdin_pos + count]
        # Store first so an out-of-range buffer faults without consuming input.
        self.memory.load_bytes(addr, data)
        self.stdin_pos += len(data)
        self.regs.write(10, len(data))

    def _retire(self, opcode: int, branch_taken: bool) -> None:
        """Account one successfully executed instruction; faults are never counted."""
        kind = classify(opcode)
        self.stats.record(kind, self.cycle_model.cycles_for(kind, branch_taken))

    def run(self, max_steps: int | None = None) -> int:
        """Step until the CPU halts or `max_steps` instructions have run.

        Returns the number of instructions executed (the halting ECALL/EBREAK
        counts as one).
        """
        count = 0
        while not self.halted and (max_steps is None or count < max_steps):
            self.step()
            count += 1
        return count
