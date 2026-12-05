"""Tests for the pure SCPI framing helpers."""

import pytest

try:
    from src.scietex.hal.dmm.base.errors import FramingError
    from src.scietex.hal.dmm.base.transport import MAX_MESSAGE_BYTES
    from src.scietex.hal.dmm.transport.framing import encode_command, split_message
except ImportError:
    from scietex.hal.dmm.base.errors import FramingError
    from scietex.hal.dmm.base.transport import MAX_MESSAGE_BYTES
    from scietex.hal.dmm.transport.framing import encode_command, split_message


def test_encode_command_appends_the_default_terminator() -> None:
    """A command is ASCII text plus ``\\n``."""
    assert encode_command(":MEAS:VOLT:DC?") == b":MEAS:VOLT:DC?\n"


def test_encode_command_accepts_another_terminator() -> None:
    """An RS-232 caller can ask for CRLF."""
    assert encode_command(":SYST:ERR?", terminator=b"\r\n") == b":SYST:ERR?\r\n"


def test_split_message_returns_the_payload_without_terminator() -> None:
    """A clean response yields its text and an empty tail."""
    assert split_message(b"1.234567\n") == (b"1.234567", b"")


def test_split_message_discards_the_usbtmc_padding() -> None:
    """The kernel pads past the terminator; the tail is not payload."""
    payload, tail = split_message(b"-1.2e-3\n\x02P\xaf")

    assert payload == b"-1.2e-3"
    assert tail == b"\x02P\xaf"


def test_split_message_strips_a_single_carriage_return() -> None:
    """CRLF framing loses the CR so both terminators look the same."""
    assert split_message(b"1.0\r\n") == (b"1.0", b"")


def test_split_message_strips_only_one_carriage_return() -> None:
    """A second CR is payload, so it is kept."""
    assert split_message(b"1.0\r\r\n") == (b"1.0\r", b"")


def test_split_message_keeps_an_empty_payload() -> None:
    """A bare terminator is an empty message, not an error."""
    assert split_message(b"\n") == (b"", b"")


def test_split_message_splits_on_the_first_terminator_only() -> None:
    """Everything after the first ``\\n`` is tail, even when it is text."""
    assert split_message(b"1.0\n2.0\n") == (b"1.0", b"2.0\n")


def test_split_message_rejects_a_missing_terminator() -> None:
    """An unterminated read is a framing failure, not a partial message."""
    with pytest.raises(FramingError, match="terminator"):
        split_message(b"1.234")


def test_split_message_rejects_an_oversized_read() -> None:
    """A read above the limit is rejected before the terminator scan."""
    with pytest.raises(FramingError, match="exceeds"):
        split_message(b"a" * (MAX_MESSAGE_BYTES + 1))


def test_split_message_accepts_a_read_at_the_limit() -> None:
    """Exactly ``max_bytes`` is legal."""
    data = b"a" * (MAX_MESSAGE_BYTES - 1) + b"\n"

    assert split_message(data) == (b"a" * (MAX_MESSAGE_BYTES - 1), b"")


def test_split_message_honours_a_custom_limit() -> None:
    """The caller can tighten the limit for a small-response command."""
    with pytest.raises(FramingError, match="exceeds the 3-byte limit"):
        split_message(b"abc\n", max_bytes=3)


def test_split_message_rejects_an_oversized_but_unterminated_read() -> None:
    """The size check wins: the error names the limit, not the terminator."""
    with pytest.raises(FramingError, match="exceeds"):
        split_message(b"a" * 5, max_bytes=4)
