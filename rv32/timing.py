"""Instruction classes and a configurable single-cycle timing model.

The model charges every retired instruction a fixed number of cycles based on
its class, plus an optional extra penalty for taken branches. It is a
bookkeeping layer over the functional CPU; it does not change what executes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict


class InstrClass(Enum):
    """Coarse instruction categories used for cycle accounting."""

    ALU = "alu"        # OP and OP-IMM
    UPPER = "upper"    # LUI, AUIPC
    LOAD = "load"
    STORE = "store"
    BRANCH = "branch"
    JUMP = "jump"      # JAL, JALR
    SYSTEM = "system"  # ECALL, EBREAK
    FENCE = "fence"    # FENCE (a no-op on this single-hart model)


_OPCODE_CLASS = {
    0x33: InstrClass.ALU,
    0x13: InstrClass.ALU,
    0x37: InstrClass.UPPER,
    0x17: InstrClass.UPPER,
    0x03: InstrClass.LOAD,
    0x23: InstrClass.STORE,
    0x63: InstrClass.BRANCH,
    0x6F: InstrClass.JUMP,
    0x67: InstrClass.JUMP,
    0x73: InstrClass.SYSTEM,
    0x0F: InstrClass.FENCE,
}


def classify(opcode: int) -> InstrClass:
    """Return the class for a 7-bit opcode; raises KeyError for unknown opcodes."""
    return _OPCODE_CLASS[opcode]


@dataclass(frozen=True)
class CycleModel:
    """Cycles charged per instruction class.

    The defaults describe a simple single-cycle datapath with a two-cycle
    memory read and a one-cycle bubble for any taken branch.
    """

    alu: int = 1
    upper: int = 1
    load: int = 2
    store: int = 1
    branch: int = 1
    jump: int = 1
    system: int = 1
    fence: int = 1
    taken_branch_penalty: int = 1

    def __post_init__(self) -> None:
        for name, value in self.__dict__.items():
            if value < 0:
                raise ValueError(f"{name} cycles must be non-negative, got {value}")

    def cycles_for(self, kind: InstrClass, branch_taken: bool = False) -> int:
        """Cycles for one retired instruction of the given class."""
        cycles = getattr(self, kind.value)
        if kind is InstrClass.BRANCH and branch_taken:
            cycles += self.taken_branch_penalty
        return cycles


# A model where every instruction costs exactly one cycle (CPI == 1).
UNIT_MODEL = CycleModel(load=1, taken_branch_penalty=0)


@dataclass
class Stats:
    """Retired-instruction and cycle totals."""

    instructions: int = 0
    cycles: int = 0
    by_class: Dict[InstrClass, int] = field(
        default_factory=lambda: {kind: 0 for kind in InstrClass}
    )

    def record(self, kind: InstrClass, cycles: int) -> None:
        self.instructions += 1
        self.cycles += cycles
        self.by_class[kind] += 1

    @property
    def cpi(self) -> float:
        """Cycles per instruction; 0.0 before anything has retired."""
        return self.cycles / self.instructions if self.instructions else 0.0
