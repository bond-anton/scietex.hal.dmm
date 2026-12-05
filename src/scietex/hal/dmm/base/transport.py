"""The transport contract shared by every digital multimeter driver.

A transport moves bytes to and from one instrument over one connection. It owns
the connection state, the command terminator at the byte level and the timeout
handling; it does not parse responses, decode numbers or interpret SCPI.

:meth:`TransportProtocol.query` is one atomic write-then-read: the command is
written, then exactly one response is read, and the response is returned without
its trailing terminator. :meth:`TransportProtocol.write` is for commands that
have no reply, such as a range change. A transport must guarantee that at most
one read is in flight, so two callers cannot consume each other's responses; the
simplest implementation is one lock around each `write`/`query` pair.

A transport raises :class:`~scietex.hal.dmm.base.errors.TransportError` and its
subclasses on failure. It never returns a partial response silently: an
unterminated read is a :class:`~scietex.hal.dmm.base.errors.FramingError` raised
by the framing helper that splits the raw bytes.

Constants:
    MAX_MESSAGE_BYTES: Largest single response a transport may return.
    MAX_ERROR_DRAIN: Largest number of error-queue entries a drain may read.
"""

from __future__ import annotations

from typing import Final, Protocol, runtime_checkable

MAX_MESSAGE_BYTES: Final = 65536
"""Largest single response a transport may return, in bytes."""

MAX_ERROR_DRAIN: Final = 16
"""Largest number of error-queue entries read before a drain gives up."""


@runtime_checkable
class TransportProtocol(Protocol):
    """
    A byte pipe to one instrument.

    A driver opens the transport once, uses it for the life of the connection and
    closes it on shutdown. :meth:`close` is idempotent; every other method
    requires an open transport and raises
    :class:`~scietex.hal.dmm.base.errors.TransportClosed` when it is closed.
    """

    @property
    def is_open(self) -> bool:
        """Whether the transport currently holds an open connection."""
        ...

    async def open(self) -> None:
        """Open the connection. Safe to call while already open."""
        ...

    async def close(self) -> None:
        """Close the connection. Safe to call more than once."""
        ...

    async def write(self, command: bytes) -> None:
        """Send a command that expects no response.

        Args:
            command: The complete command frame, terminator included.

        Raises:
            TransportError: The write failed.
            TransportClosed: The transport is not open.
        """
        ...

    async def query(self, command: bytes, *, timeout: float | None = None) -> bytes:
        """
        Write one command and return exactly one response.

        The write and the following read are atomic with respect to other
        callers: no other command can be written between them, and the response
        cannot be consumed by another read. The returned bytes exclude the
        trailing terminator and any padding past it.

        Args:
            command: The complete command frame, terminator included.
            timeout: Per-query deadline in seconds, or ``None`` for the
                transport's configured timeout.

        Returns:
            bytes: The response payload without its trailing terminator.

        Raises:
            TransportError: The write or read failed.
            TransportTimeout: The deadline expired.
            TransportClosed: The transport is not open.
        """
        ...

    async def reset(self) -> None:
        """Return the instrument to a known idle state on an open connection.

        A reset recycles an existing connection: it is allowed on an open
        transport and on one that a failed transfer left dead, where it performs
        the recovery. A never-opened or cleanly closed transport has nothing to
        reset and raises ``TransportClosed`` rather than implicitly opening the
        connection.

        Raises:
            TransportError: The reset failed.
            TransportClosed: The transport is not open and not dead.
        """
        ...
