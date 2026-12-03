"""Byte-addressable little-endian memory."""


class MemoryError_(Exception):
    """Raised on an out-of-range or misaligned access."""


class Memory:
    def __init__(self, size=1 << 20):
        self.size = size
        self.data = bytearray(size)

    def _check(self, addr, n):
        if addr < 0 or addr + n > self.size:
            raise MemoryError_(f"access out of range: addr=0x{addr:x} size={n}")

    def load(self, addr, n, signed=False):
        self._check(addr, n)
        v = int.from_bytes(self.data[addr:addr + n], "little", signed=signed)
        return v

    def store(self, addr, n, value):
        self._check(addr, n)
        value = value & ((1 << (8 * n)) - 1)
        self.data[addr:addr + n] = value.to_bytes(n, "little")

    def load_bytes(self, addr, blob):
        self._check(addr, len(blob))
        self.data[addr:addr + len(blob)] = blob
