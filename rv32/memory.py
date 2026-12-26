"""Byte-addressable little-endian memory."""

from __future__ import annotations


class MemoryError_(Exception):
    """Raised on an out-of-range or misaligned access."""


class Memory:
    def __init__(self, size: int = 1 << 20) -> None:
        if size <= 0:
            raise ValueError(f"memory size must be positive, got {size}")
        if size > 1 << 32:
            raise ValueError(f"memory size exceeds the 32-bit address space: {size}")
        self.size = size
        self.data = bytearray(size)

    def _check(self, addr: int, n: int) -> None:
        if addr < 0 or addr + n > self.size:
            raise MemoryError_(f"access out of range: addr=0x{addr:x} size={n}")

    def load(self, addr: int, n: int, signed: bool = False) -> int:
        self._check(addr, n)
        v = int.from_bytes(self.data[addr:addr + n], "little", signed=signed)
        return v

    def store(self, addr: int, n: int, value: int) -> None:
        self._check(addr, n)
        value = value & ((1 << (8 * n)) - 1)
        self.data[addr:addr + n] = value.to_bytes(n, "little")

    def load_bytes(self, addr: int, blob: bytes) -> None:
        self._check(addr, len(blob))
        self.data[addr:addr + len(blob)] = blob

    def read_bytes(self, addr: int, n: int) -> bytes:
        """Return `n` raw bytes starting at `addr` (the inverse of `load_bytes`)."""
        self._check(addr, n)
        return bytes(self.data[addr:addr + n])
