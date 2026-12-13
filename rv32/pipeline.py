"""Trace-driven five-stage pipeline timing model (IF, ID, EX, MEM, WB).

The functional `CPU` executes each instruction; this module replays that
instruction stream through a classic in-order pipeline and works out when each
instruction occupies each stage. It never changes architectural results.

Assumptions:

* Separate instruction and data memories, so fetch and MEM never conflict.
* The register file writes in the first half of a cycle and reads in the
  second, so a consumer in ID may read a value written by WB in the same cycle.
* Jumps resolve in EX: any jump that changes pc squashes the wrong-path
  fetches, so the next correct instruction is fetched in the cycle after the
  jump's EX (two bubbles).
* Conditional branches are resolved in EX too, and a wrong prediction costs the
  same two bubbles. The predictor is chosen with `PipelineConfig.predictor`:
  `not-taken` (the default; every taken branch is a misprediction), `btfn`
  (static: backward branches predicted taken, forward ones not taken; the
  target is known in ID, so a correctly predicted taken branch costs one
  bubble) and `bimodal` (a table of 2-bit saturating counters indexed by pc,
  with an ideal branch target buffer, so a correctly predicted taken branch
  costs nothing).
* Every source register is needed at the start of EX (stores included).
* With forwarding, ALU-style results are bypassed from the end of EX and load
  results from the end of MEM, so only a load followed by a dependent
  instruction stalls (one cycle). Without forwarding a consumer waits until
  the producer has written back.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

from rv32.cpu import CPU
from rv32.decode import extract_fields, imm_b

PREDICTORS = ("not-taken", "btfn", "bimodal")

# opcodes
_OP, _OP_IMM, _LOAD, _STORE = 0x33, 0x13, 0x03, 0x23
_LUI, _AUIPC, _BRANCH, _JAL, _JALR, _SYSTEM = 0x37, 0x17, 0x63, 0x6F, 0x67, 0x73

_A0, _A7 = 10, 17


@dataclass(frozen=True)
class PipelineConfig:
    """Pipeline options."""

    forwarding: bool = True
    predictor: str = "not-taken"
    bimodal_entries: int = 64

    def __post_init__(self) -> None:
        if self.predictor not in PREDICTORS:
            raise ValueError(f"unknown predictor {self.predictor!r}; choose from {PREDICTORS}")
        if self.bimodal_entries < 1:
            raise ValueError("bimodal_entries must be positive")


class BranchPredictor:
    """Direction predictor for conditional branches."""

    def __init__(self, config: PipelineConfig) -> None:
        self.kind = config.predictor
        self._entries = config.bimodal_entries
        self._counters = [1] * self._entries  # weakly not taken

    def predict(self, pc: int, offset: int) -> bool:
        if self.kind == "btfn":
            return offset < 0
        if self.kind == "bimodal":
            return self._counters[(pc >> 2) % self._entries] >= 2
        return False

    def update(self, pc: int, taken: bool) -> None:
        if self.kind != "bimodal":
            return
        i = (pc >> 2) % self._entries
        self._counters[i] = min(3, self._counters[i] + 1) if taken else max(0, self._counters[i] - 1)

    @property
    def taken_bubbles(self) -> int:
        """Cycles lost when a taken branch is predicted correctly."""
        return 1 if self.kind == "btfn" else 0


@dataclass(frozen=True)
class Record:
    """Timing for one instruction. Stage fields are 1-based cycle numbers."""

    pc: int
    word: int
    fetch: int     # first cycle in IF
    decode: int    # first cycle in ID
    execute: int   # cycle in EX
    memory: int    # cycle in MEM
    writeback: int  # cycle in WB
    data_stalls: int      # extra cycles spent in ID waiting for operands
    control_bubbles: int  # fetch cycles lost to a preceding taken branch or jump


@dataclass
class PipelineResult:
    """Outcome of a pipeline simulation."""

    records: List[Record]
    branches: int = 0           # conditional branches executed
    mispredictions: int = 0     # of those, how many were predicted wrongly

    @property
    def instructions(self) -> int:
        return len(self.records)

    @property
    def cycles(self) -> int:
        """Cycle in which the last instruction writes back (0 if none ran)."""
        return self.records[-1].writeback if self.records else 0

    @property
    def cpi(self) -> float:
        return self.cycles / self.instructions if self.instructions else 0.0

    @property
    def data_stall_cycles(self) -> int:
        return sum(r.data_stalls for r in self.records)

    @property
    def control_bubble_cycles(self) -> int:
        return sum(r.control_bubbles for r in self.records)


def sources_and_dest(word: int) -> Tuple[Tuple[int, ...], Optional[int]]:
    """Registers read and the register written by an instruction word.

    x0 is excluded from both: it never creates a dependency.
    """
    f = extract_fields(word)
    op = f.opcode
    if op in (_OP, _STORE, _BRANCH):
        srcs: Tuple[int, ...] = (f.rs1, f.rs2)
    elif op in (_OP_IMM, _LOAD, _JALR):
        srcs = (f.rs1,)
    elif op == _SYSTEM and word == 0x00000073:
        srcs = (_A7, _A0)  # the exit syscall reads the number and the code
    else:
        srcs = ()
    writes = op in (_OP, _OP_IMM, _LOAD, _LUI, _AUIPC, _JAL, _JALR)
    dest = f.rd if writes and f.rd != 0 else None
    return tuple(s for s in srcs if s != 0), dest


class _Scheduler:
    """Assigns stage cycles to instructions one at a time, in program order."""

    def __init__(self, config: PipelineConfig) -> None:
        self.config = config
        self.records: List[Record] = []
        self._prev_decode = 0
        self._prev_execute = 0
        self._redirect = 0  # earliest fetch cycle forced by a taken branch/jump
        # register -> earliest cycle a consumer can be in EX
        self._ready: dict[int, int] = {}

    def add(self, pc: int, word: int, redirect: str = "none") -> None:
        """Schedule one instruction.

        `redirect` says when the following fetch is steered: "none" (the
        sequential instruction is right), "decode" (a correctly predicted
        taken branch, target known in ID) or "execute" (resolved in EX).
        """
        srcs, dest = sources_and_dest(word)
        natural_fetch = max(self._prev_decode, 1)
        fetch = max(natural_fetch, self._redirect)
        # Bubbles are measured from when the next sequential instruction would
        # have been fetched; time it spends waiting behind a stall is not one.
        bubbles = 0
        if self._redirect:
            bubbles = fetch - max(natural_fetch, self._prev_execute - 1)
        # The instruction enters ID once the previous one has moved on to EX.
        decode = max(fetch + 1, self._prev_execute)
        unstalled = decode + 1
        needed = max((self._ready.get(s, 0) for s in srcs), default=0)
        execute = max(unstalled, needed)
        self.records.append(Record(
            pc=pc, word=word, fetch=fetch, decode=decode, execute=execute,
            memory=execute + 1, writeback=execute + 2,
            data_stalls=execute - unstalled, control_bubbles=bubbles,
        ))
        self._prev_decode = decode
        self._prev_execute = execute
        if dest is not None:
            is_load = extract_fields(word).opcode == _LOAD
            if self.config.forwarding:
                self._ready[dest] = execute + (2 if is_load else 1)
            else:
                self._ready[dest] = execute + 3  # one cycle after the producer's WB
        if redirect == "execute":
            self._redirect = execute + 1
        elif redirect == "decode":
            self._redirect = execute  # one cycle after the last cycle in ID
        else:
            self._redirect = 0


def simulate(cpu: CPU, config: Optional[PipelineConfig] = None,
             max_steps: Optional[int] = None) -> PipelineResult:
    """Run `cpu` to halt (or `max_steps`) and time the stream on the pipeline.

    Exceptions raised by the functional CPU (illegal instruction, misaligned
    access, ...) propagate unchanged.
    """
    config = config if config is not None else PipelineConfig()
    sched = _Scheduler(config)
    predictor = BranchPredictor(config)
    branches = mispredictions = 0
    count = 0
    while not cpu.halted and (max_steps is None or count < max_steps):
        pc = cpu.pc
        word = cpu.memory.load(pc, 4)
        cpu.step()
        count += 1
        moved = cpu.pc != ((pc + 4) & 0xFFFFFFFF) and not cpu.halted
        redirect = "execute" if moved else "none"
        if word & 0x7F == _BRANCH:
            # A branch to the next instruction is indistinguishable from not taken.
            branches += 1
            predicted = predictor.predict(pc, imm_b(word))
            predictor.update(pc, moved)
            if predicted != moved:
                mispredictions += 1
                redirect = "execute"
            elif moved and predictor.taken_bubbles:
                redirect = "decode"
            else:
                redirect = "none"
        sched.add(pc, word, redirect)
    return PipelineResult(sched.records, branches, mispredictions)


def render_diagram(result: PipelineResult, disasm=None, limit: Optional[int] = None) -> List[str]:
    """Draw a pipeline diagram: one row per instruction, one column per cycle.

    Stages are F, D, X, M, W. A lowercase letter marks a cycle in which the
    instruction is held in that stage (waiting in IF or ID).
    """
    records = result.records if limit is None else result.records[:limit]
    if not records:
        return []
    last = max(r.writeback for r in records)
    header = "cycle".ljust(28) + "".join(f"{c % 100:>3}" for c in range(1, last + 1))
    lines = [header]
    for r in records:
        cells = ["  ."] * last
        for c in range(r.fetch, r.decode):
            cells[c - 1] = "  F" if c == r.decode - 1 else "  f"
        for c in range(r.decode, r.execute):
            cells[c - 1] = "  D" if c == r.execute - 1 else "  d"
        cells[r.execute - 1] = "  X"
        cells[r.memory - 1] = "  M"
        cells[r.writeback - 1] = "  W"
        text = disasm(r.word, r.pc) if disasm else f"{r.word:08x}"
        lines.append(f"{r.pc:08x} {text:<19.19}".ljust(28) + "".join(cells))
    return lines
