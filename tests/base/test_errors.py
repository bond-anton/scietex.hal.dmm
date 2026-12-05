"""Tests for the package exception hierarchy and the SCPI error payload."""

import pytest

try:
    from src.scietex.hal.dmm.base.errors import (
        DmmError,
        FramingError,
        ScpiError,
        TransportClosed,
        TransportError,
        TransportTimeout,
        UnexpectedResponse,
    )
except ImportError:
    from scietex.hal.dmm.base.errors import (
        DmmError,
        FramingError,
        ScpiError,
        TransportClosed,
        TransportError,
        TransportTimeout,
        UnexpectedResponse,
    )


def test_every_error_derives_from_the_package_base() -> None:
    """One ``except DmmError`` catches the whole stack."""
    assert issubclass(TransportError, DmmError)
    assert issubclass(TransportClosed, TransportError)
    assert issubclass(TransportTimeout, TransportError)
    assert issubclass(FramingError, DmmError)
    assert issubclass(UnexpectedResponse, DmmError)
    assert issubclass(ScpiError, DmmError)


def test_transport_timeout_requires_recovery_by_default() -> None:
    """A timeout leaves the pipe out of step, so recovery is the default."""
    assert TransportTimeout.requires_recovery is True
    assert TransportTimeout("timed out").requires_recovery is True


def test_scpi_error_exposes_code_message_and_command() -> None:
    """The numeric fields stay separate from the rendered message."""
    error = ScpiError(-113, "Undefined header", command=":VOLT:DC?BOGUS")

    assert error.code == -113
    assert error.message == "Undefined header"
    assert error.command == ":VOLT:DC?BOGUS"


def test_scpi_error_renders_code_and_quoted_message() -> None:
    """The text is ``code,"message"``, without a command when unknown."""
    error = ScpiError(-113, "Undefined header")

    assert error.command is None
    assert str(error) == '-113,"Undefined header"'


def test_scpi_error_appends_the_offending_command() -> None:
    """A known command follows the quoted message in parentheses."""
    error = ScpiError(-222, "Data out of range", command=":VOLT:DC 1e9")

    assert str(error) == '-222,"Data out of range" (:VOLT:DC 1e9)'


def test_scpi_error_is_catchable_as_a_dmm_error() -> None:
    """The device error is part of the package hierarchy."""
    with pytest.raises(DmmError):
        raise ScpiError(0, "No error")
