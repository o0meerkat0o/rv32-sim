import pytest

from rv32.regfile import RegisterFile


def test_x0_is_hardwired_zero():
    r = RegisterFile()
    r.write(0, 123)
    assert r.read(0) == 0


def test_write_read():
    r = RegisterFile()
    r.write(5, 42)
    assert r.read(5) == 42


def test_values_wrap_to_32_bits():
    r = RegisterFile()
    r.write(1, 0x1_0000_0005)
    assert r.read(1) == 5
    r.write(2, -1)
    assert r.read(2) == 0xFFFFFFFF


def test_read_signed():
    r = RegisterFile()
    r.write(3, -2)
    assert r.read_signed(3) == -2
    r.write(4, 7)
    assert r.read_signed(4) == 7


def test_index_out_of_range():
    r = RegisterFile()
    with pytest.raises(IndexError):
        r.read(32)
    with pytest.raises(IndexError):
        r.write(-1, 0)
