"""String and character literal escapes: octal forms and malformed strings."""
import pytest

from rv32.asm_parse import AsmError
from rv32.assembler import assemble


def data_of(directive: str) -> bytes:
    return bytes(assemble(".data\n" + directive).data)


def test_octal_escapes_in_ascii() -> None:
    assert data_of('.ascii "\\101\\102"') == b"AB"


def test_octal_escape_lengths() -> None:
    assert data_of('.ascii "\\0"') == b"\x00"
    assert data_of('.ascii "\\12"') == b"\n"
    # at most three digits are consumed; the fourth is literal text
    assert data_of('.ascii "\\1011"') == b"A1"


def test_octal_escape_stops_at_non_octal_digit() -> None:
    assert data_of('.ascii "\\18"') == b"\x018"


def test_octal_escape_wraps_to_a_byte() -> None:
    assert data_of('.ascii "\\777"') == b"\xff"


def test_octal_escape_with_asciz_terminator() -> None:
    assert data_of('.asciz "a\\0b"') == b"a\x00b\x00"


def test_octal_in_character_literal() -> None:
    assert data_of(".byte '\\101', '\\0'") == b"A\x00"


def test_escaped_quote_still_allowed() -> None:
    assert data_of('.ascii "say \\"hi\\""') == b'say "hi"'


def test_comma_separated_strings_still_work() -> None:
    assert data_of('.ascii "a", "b"') == b"ab"


def test_adjacent_strings_are_rejected() -> None:
    with pytest.raises(AsmError):
        assemble('.data\n.asciz "a" "b"')


def test_stray_quote_inside_string_is_rejected() -> None:
    with pytest.raises(AsmError):
        assemble('.data\n.ascii "a"b"')


def test_backslash_before_closing_quote_is_unterminated() -> None:
    with pytest.raises(AsmError):
        assemble('.data\n.ascii "abc\\"')


def test_leading_zero_octal_escape() -> None:
    assert data_of('.ascii "\\012\\00"') == b"\n\x00"
