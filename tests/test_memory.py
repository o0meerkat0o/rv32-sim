import pytest

from rv32.memory import Memory, MemoryError_


def test_word_is_little_endian():
    m = Memory(64)
    m.store(0, 4, 0x11223344)
    assert m.load(0, 1) == 0x44
    assert m.load(1, 1) == 0x33
    assert m.load(3, 1) == 0x11
    assert m.load(0, 4) == 0x11223344


def test_signed_vs_unsigned_loads():
    m = Memory(64)
    m.store(8, 1, 0x80)
    assert m.load(8, 1) == 0x80
    assert m.load(8, 1, signed=True) == -128
    m.store(10, 2, 0xFFFE)
    assert m.load(10, 2, signed=True) == -2


def test_store_truncates_to_width():
    m = Memory(64)
    m.store(0, 1, 0x1FF)
    assert m.load(0, 1) == 0xFF
    assert m.load(1, 1) == 0


def test_out_of_range():
    m = Memory(16)
    with pytest.raises(MemoryError_):
        m.load(16, 1)
    with pytest.raises(MemoryError_):
        m.store(14, 4, 0)
    with pytest.raises(MemoryError_):
        m.load(-1, 1)


def test_load_bytes():
    m = Memory(16)
    m.load_bytes(4, b"\x01\x02\x03\x04")
    assert m.load(4, 4) == 0x04030201


def test_read_bytes_round_trips_load_bytes():
    m = Memory(16)
    m.load_bytes(2, b"\xde\xad\xbe\xef")
    assert m.read_bytes(2, 4) == b"\xde\xad\xbe\xef"
    assert m.read_bytes(0, 2) == b"\x00\x00"
    assert m.read_bytes(5, 0) == b""


def test_read_bytes_is_a_copy():
    m = Memory(8)
    blob = m.read_bytes(0, 4)
    m.store(0, 4, 0xFFFFFFFF)
    assert blob == b"\x00\x00\x00\x00"


def test_read_bytes_bounds():
    m = Memory(8)
    assert m.read_bytes(4, 4) == b"\x00" * 4  # exactly reaches the end
    with pytest.raises(MemoryError_):
        m.read_bytes(5, 4)
    with pytest.raises(MemoryError_):
        m.read_bytes(-1, 1)


def test_access_ending_at_last_byte_is_allowed():
    m = Memory(8)
    m.store(4, 4, 0xAABBCCDD)
    assert m.load(7, 1) == 0xAA


@pytest.mark.parametrize("size", [0, -4, (1 << 32) + 1])
def test_invalid_size_rejected(size):
    with pytest.raises(ValueError):
        Memory(size)
