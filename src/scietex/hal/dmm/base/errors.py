"""Errors shared by digital multimeter drivers.

These failures are transport-independent: they describe a driver that cannot
answer, a response that is not one terminated message, a response that cannot
belong to its command, or a device that reported a SCPI error. The transport
raises its own subclasses of :class:`TransportError`, so a caller can catch one
package base class around the whole stack.

Classes:
    DmmError: Base class for every error raised by this package.
    TransportError: The byte pipe failed.
    TransportClosed: The transport was used after it was closed.
    TransportTimeout: A transport operation exceeded its deadline.
    FramingError: A response is not one terminated SCPI message.
    UnexpectedResponse: A response cannot belong to the command it answers.
    ScpiError: The device reported a SCPI error for a command.
"""

from __future__ import annotations


class DmmError(Exception):
    """Base class for every error raised by this package."""


class TransportError(DmmError):
    """The byte pipe failed: open, write, read, reset or close."""


class TransportClosed(TransportError):
    """The transport was used after it was closed."""


class TransportTimeout(TransportError):
    """A transport operation exceeded its deadline.

    Attributes:
        requires_recovery (bool): Whether the transport must be reset or
            reopened before the next request. A timeout leaves the command and
            the response out of step, so the default is ``True``; a transport
            that realigns itself overrides it.
    """

    requires_recovery: bool = True


class FramingError(DmmError):
    """A response is not one terminated SCPI message."""


class UnexpectedResponse(DmmError):
    """A response cannot belong to the command it answers."""


class ScpiError(DmmError):
    """
    The device reported a SCPI error for a command.

    Args:
        code: The numeric error code from ``:SYST:ERR?``.
        message: The device-supplied error message.
        command: The command that produced the error, when known.

    Attributes:
        code (int): The numeric error code.
        message (str): The device-supplied message.
        command (str | None): The offending command, or ``None`` when unknown.
    """

    def __init__(self, code: int, message: str, *, command: str | None = None) -> None:
        self.code = code
        self.message = message
        self.command = command
        super().__init__(self._render())

    def __str__(self) -> str:
        """Render the code, the quoted message and the command when known."""
        return self._render()

    def _render(self) -> str:
        rendered = f'{self.code},"{self.message}"'
        if self.command is None:
            return rendered
        return f"{rendered} ({self.command})"
