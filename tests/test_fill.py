"""The .fill directive: REPEAT[, SIZE[, VALUE]]."""

import pytest

from rv32.assembler import AsmError, assemble


def data_of(body: str) -> bytes:
    return assemble(".text\nnop\n.data\n" + body).data


def test_fill_defaults_to_zero_bytes():
    assert data_of(".fill 3") == b"\0\0\0"


def test_fill_size_one_with_value():
    assert data_of(".fill 4, 1, 0xAB") == b"\xab" * 4


def test_fill_words_are_little_endian():
    assert data_of(".fill 2, 4, 0x11223344") == bytes([0x44, 0x33, 0x22, 0x11] * 2)


def test_fill_halfwords():
    assert data_of(".fill 3, 2, 0x1234") == bytes([0x34, 0x12] * 3)


def test_fill_negative_values_wrap_to_width():
    assert data_of(".fill 1, 1, -1") == b"\xff"
    assert data_of(".fill 1, 2, -2") == b"\xfe\xff"
    assert data_of(".fill 1, 4, -1") == b"\xff\xff\xff\xff"


def test_fill_size_above_four_zero_extends():
    assert data_of(".fill 1, 8, 0x01020304") == bytes([4, 3, 2, 1, 0, 0, 0, 0])


def test_fill_zero_repeat_emits_nothing():
    assert data_of("a: .fill 0, 4, 7\nb: .byte 9") == b"\x09"


def test_fill_advances_labels():
    prog = assemble(".text\nnop\n.data\na: .fill 3, 2\nb: .byte 1")
    assert prog.symbols["b"] - prog.symbols["a"] == 6


def test_fill_value_may_be_a_label():
    prog = assemble(".text\nnop\n.data\nhere: .fill 1, 4, here")
    assert int.from_bytes(prog.data, "little") == prog.symbols["here"]


def test_fill_accepts_expressions_and_constants():
    assert data_of(".equ N, 2\n.fill N*2, 1, N+1") == b"\x03" * 4


@pytest.mark.parametrize("body", [
    ".fill",
    ".fill 1, 2, 3, 4",
    ".fill -1",
    ".fill 1, 9",
    ".fill 1, 1, 256",
    ".fill 1, 2, 0x10000",
    ".fill 1, 1, -129",
    ".fill 100000000",
    ".fill 1, 0, 5",
])
def test_fill_errors(body):
    with pytest.raises(AsmError):
        data_of(body)


def test_fill_not_allowed_in_text():
    with pytest.raises(AsmError):
        assemble(".fill 1")
