"""Asyncio TCP transport over a raw SCPI socket.

The transport owns one TCP connection, normally to port 5025 on a LAN-attached
instrument, and moves one terminated SCPI message per call. It speaks the same
SCPI framing as the USBTMC and serial transports, so a driver written against
:class:`~scietex.hal.dmm.base.transport.TransportProtocol` works unchanged over
any of the three links.

**One connection, held open.** The UT8806E's SCPI socket accepts a single
connection at a time and is unreliable at accepting a new one: a second
connection opened while the first is still open wedges, and a reconnect after a
close often times out or is reset. The transport therefore opens the socket
once and keeps it for the life of the connection; it never reconnects per
query. :meth:`TcpDevice.reset` recycles the existing connection rather than
opening a new one.

**Reads are bounded by a deadline.** Every read is guarded by an asyncio
deadline, so a silent device costs one timeout instead of hanging the caller.
A timeout does not poison the transport: the next query flushes stale input
before writing, so the raised
:class:`~scietex.hal.dmm.base.errors.TransportTimeout` carries
``requires_recovery = False``.

**One read in flight.** ``write`` and ``query`` share one
:class:`asyncio.Lock`. A query writes its command and reads the reply inside
one critical section, so a response can never pair with another caller's
command and two reads are never outstanding at once.

Classes:
    TcpDevice: The TCP transport.

Exports:
    TcpDevice: The TCP transport.
"""

from __future__ import annotations

import asyncio
import time
from typing import Final

from ..base.errors import (
    FramingError,
    TransportClosed,
    TransportError,
    TransportTimeout,
)
from ..base.transport import MAX_MESSAGE_BYTES
from .framing import split_message

__all__ = ["TcpDevice"]

READ_SIZE: Final = 4096
"""Bytes requested from the socket per read call."""

DEFAULT_PORT: Final = 5025
"""Default SCPI raw-socket port, the UT8806E's LAN SCPI port."""

DEFAULT_READ_TIMEOUT: Final = 6.0
"""Default per-query read deadline in seconds.

The UT8806E takes about 4.8 s for an AC measurement, so the default sits above
that; a socket read is bounded by an asyncio deadline and does not wedge the
connection the way a USBTMC overrun does.
"""


def _terminate(command: bytes) -> bytes:
    """Append a ``\\n`` terminator when missing; never strip extras."""
    if command.endswith(b"\n"):
        return command
    return command + b"\n"


class TcpDevice:
    """
    A TCP byte pipe to one instrument.

    The instance satisfies
    :class:`~scietex.hal.dmm.base.transport.TransportProtocol`. It is closed when
    constructed; :meth:`open` connects the socket and :meth:`close` releases it.
    A protocol failure such as
    :class:`~scietex.hal.dmm.base.errors.FramingError` leaves the connection
    open: the next :meth:`query` flushes the stale input before writing, so only
    a broken connection needs :meth:`reset`.

    Args:
        host: The instrument's host name or IP address.
        port: The SCPI raw-socket port.
        read_timeout: Default per-query read deadline in seconds.
        max_message_bytes: Largest accepted response, in bytes.

    Attributes:
        is_open (bool): Whether the transport holds a usable open connection.
        is_dead (bool): Whether a fatal transfer failure requires a reset.
        host (str): The host the transport connects to.
        port (int): The port the transport connects to.
    """

    def __init__(
        self,
        host: str = "192.168.10.5",
        port: int = DEFAULT_PORT,
        *,
        read_timeout: float = DEFAULT_READ_TIMEOUT,
        max_message_bytes: int = MAX_MESSAGE_BYTES,
    ) -> None:
        self._host = str(host)
        self._port = int(port)
        self._read_timeout = float(read_timeout)
        self._max_message_bytes = int(max_message_bytes)
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._dead = False
        self._lock = asyncio.Lock()

    @property
    def is_open(self) -> bool:
        """Whether the transport holds a usable open connection."""
        return self._writer is not None and not self._dead

    @property
    def is_dead(self) -> bool:
        """Whether a fatal transfer failure requires a reset."""
        return self._dead

    @property
    def host(self) -> str:
        """The host the transport connects to."""
        return self._host

    @property
    def port(self) -> int:
        """The port the transport connects to."""
        return self._port

    def _ensure_usable(self) -> None:
        """Raise when the transport is closed or dead."""
        if self._dead:
            raise TransportClosed(
                f"{self._host}:{self._port} is unusable after a transport "
                "failure; call reset()"
            )
        if self._writer is None:
            raise TransportClosed(f"{self._host}:{self._port} is not open")

    async def open(self) -> None:
        """
        Connect the socket.

        Opening an already-open transport is a no-op. Opening a transport whose
        connection failed performs the same recovery as :meth:`reset`.

        Raises:
            TransportError: The host refused the connection or is unreachable.
        """
        async with self._lock:
            if self.is_open:
                return
            if self._dead or self._writer is not None:
                await self._reopen_locked()
                return
            await self._connect_locked()

    async def close(self) -> None:
        """Close the connection. Safe to repeat."""
        async with self._lock:
            self._close_writer()
            self._dead = False

    async def write(self, command: bytes) -> None:
        """
        Send a command that expects no response.

        A command without a trailing ``\\n`` gets one appended; a command that
        already ends with the terminator is sent unchanged.

        Args:
            command: The command frame, terminator optional.

        Raises:
            TransportError: The write failed.
            TransportClosed: The transport is not open or is dead.
        """
        self._ensure_usable()
        async with self._lock:
            self._ensure_usable()
            writer = self._writer
            if writer is None:
                raise TransportClosed(f"{self._host}:{self._port} is not open")
            try:
                writer.write(_terminate(command))
                await writer.drain()
            except asyncio.CancelledError:
                # The write may have reached the wire: the state is unknown.
                self._dead = True
                raise
            except OSError as exc:
                self._dead = True
                raise TransportError(
                    f"write to {self._host}:{self._port} failed: {exc}"
                ) from exc

    async def query(self, command: bytes, *, timeout: float | None = None) -> bytes:
        """
        Write one command and return exactly one response.

        The write and the read happen inside one critical section, so no other
        command can be written between them. Stale input is flushed before the
        write, so a reply that missed an earlier deadline cannot be read as the
        answer to this command. The returned bytes exclude the trailing
        terminator and any padding past it.

        Args:
            command: The command frame, terminator optional.
            timeout: Per-query read deadline in seconds, or ``None`` for the
                transport's configured deadline.

        Returns:
            bytes: The response payload without its terminator.

        Raises:
            FramingError: The response has no terminator or is a definite-length
                block.
            TransportError: The write or read failed.
            TransportTimeout: The deadline expired.
            TransportClosed: The transport is not open or is dead.
        """
        self._ensure_usable()
        async with self._lock:
            self._ensure_usable()
            reader = self._reader
            writer = self._writer
            if reader is None or writer is None:
                raise TransportClosed(f"{self._host}:{self._port} is not open")
            seconds = self._read_timeout if timeout is None else float(timeout)
            try:
                await self._drain_reader(reader)
                writer.write(_terminate(command))
                await writer.drain()
            except asyncio.CancelledError:
                # The write may have reached the wire: the state is unknown.
                self._dead = True
                raise
            except OSError as exc:
                self._dead = True
                raise TransportError(
                    f"write to {self._host}:{self._port} failed: {exc}"
                ) from exc
            deadline = time.monotonic() + seconds
            try:
                raw = await self._read_until_terminator(reader, deadline, seconds)
            except asyncio.CancelledError:
                self._dead = True
                raise
            except TransportTimeout:
                raise
            except OSError as exc:
                self._dead = True
                raise TransportError(
                    f"read from {self._host}:{self._port} failed: {exc}"
                ) from exc
            if b"\n" not in raw:
                # No terminator means the rest of the message is still coming;
                # the stream cannot be realigned in place, so the unconsumed
                # remainder would be read as the next reply.
                self._dead = True
            payload, _tail = split_message(raw, max_bytes=self._max_message_bytes)
            if payload.startswith(b"#"):
                # A definite-length block can leave unconsumed bytes behind, so
                # the next query would read them as its reply.
                self._dead = True
                raise FramingError(
                    f"definite-length block response is out of scope: {payload!r}"
                )
            return payload

    async def reset(self) -> None:
        """
        Discard the connection and reconnect.

        A reset recycles an existing connection, so it requires the transport to
        be open or dead. A dead transport must stay reset-able: that is the
        recovery path. A never-opened or cleanly closed transport has nothing to
        reset and raises
        :class:`~scietex.hal.dmm.base.errors.TransportClosed` instead of silently
        opening the connection.

        Raises:
            TransportClosed: The transport was never opened or was cleanly
                closed.
            TransportError: The connection could not be re-established.
        """
        async with self._lock:
            if self._writer is None and not self._dead:
                raise TransportClosed(
                    f"{self._host}:{self._port} is not open; nothing to reset"
                )
            await self._reopen_locked()

    async def _reopen_locked(self) -> None:
        """Replace the connection; caller holds the lock."""
        self._close_writer()
        try:
            await self._connect_locked()
        except BaseException:
            # Keep is_dead meaning "reset still required", so a later open()
            # takes the recovery branch again.
            self._dead = True
            raise
        self._dead = False

    async def _connect_locked(self) -> None:
        """Open the socket and translate failures; caller holds the lock."""
        try:
            reader, writer = await asyncio.open_connection(self._host, self._port)
        except OSError as exc:
            raise TransportError(
                f"cannot connect to {self._host}:{self._port}: {exc}"
            ) from exc
        self._reader = reader
        self._writer = writer

    async def _drain_reader(self, reader: asyncio.StreamReader) -> int:
        """Discard queued input until the socket would block."""
        discarded = 0
        while True:
            try:
                chunk = await asyncio.wait_for(reader.read(READ_SIZE), timeout=0)
            except asyncio.TimeoutError:
                break
            except OSError:
                break
            if not chunk:
                break
            discarded += len(chunk)
        return discarded

    async def _read_until_terminator(
        self, reader: asyncio.StreamReader, deadline: float, seconds: float
    ) -> bytes:
        """Read chunks until the first terminator or the deadline expires."""
        chunks: list[bytes] = []
        total = 0
        while total < self._max_message_bytes:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise self._timeout_error(seconds)
            try:
                chunk = await asyncio.wait_for(
                    reader.read(min(READ_SIZE, self._max_message_bytes - total)),
                    timeout=remaining,
                )
            except asyncio.TimeoutError:
                raise self._timeout_error(seconds) from None
            if not chunk:
                raise OSError("connection closed before a response")
            chunks.append(chunk)
            total += len(chunk)
            if b"\n" in chunk:
                break
        return b"".join(chunks)

    def _timeout_error(self, seconds: float) -> TransportTimeout:
        """Build a timeout that requests a flush, not a reset."""
        error = TransportTimeout(
            f"no response from {self._host}:{self._port} within {seconds:g}s"
        )
        error.requires_recovery = False
        return error

    def _close_writer(self) -> None:
        """Close the connection if one is held; never raise."""
        writer, self._writer = self._writer, None
        self._reader = None
        if writer is None:
            return
        try:
            writer.close()
        except OSError:
            # The connection is being discarded either way; a failed close means
            # it was already gone, not that the transport stays usable.
            return
