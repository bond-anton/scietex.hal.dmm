"""Asyncio VXI-11 transport over the ``scietex.vxi11`` client.

The transport owns one VXI-11 link to a LAN-attached instrument and moves one
terminated SCPI message per call. It speaks the same SCPI framing as the
USBTMC, serial and TCP transports, so a driver written against
:class:`~scietex.hal.dmm.base.transport.TransportProtocol` works unchanged over
any of the four links.

**One link, held open.** The VXI-11 core channel is a stateful RPC link: the
portmapper resolves the core port, ``create_link`` opens the link and
``destroy_link`` closes it. The transport opens the link once and keeps it for
the life of the connection; it never reconnects per query.
:meth:`Vxi11Device.reset` destroys the link and creates a new one.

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
    Vxi11Device: The VXI-11 transport.

Exports:
    Vxi11Device: The VXI-11 transport.
"""

from __future__ import annotations

import asyncio
import time
from typing import Final

from scietex.vxi11 import Vxi11Device as _Vxi11Client
from scietex.vxi11 import Vxi11Error

from ..base.errors import (
    FramingError,
    TransportClosed,
    TransportError,
    TransportTimeout,
)
from ..base.transport import MAX_MESSAGE_BYTES
from .framing import split_message

__all__ = ["Vxi11Device"]

DEFAULT_DEVICE: Final = "inst0"
"""Default VXI-11 device name, the instrument's default interface."""

DEFAULT_READ_TIMEOUT: Final = 6.0
"""Default per-query read deadline in seconds.

The UT8806E takes about 4.8 s for an AC measurement, so the default sits above
that; a VXI-11 read is bounded by an asyncio deadline and does not wedge the
link the way a USBTMC overrun does.
"""


def _terminate(command: bytes) -> bytes:
    """Append a ``\\n`` terminator when missing; never strip extras."""
    if command.endswith(b"\n"):
        return command
    return command + b"\n"


class Vxi11Device:
    """
    A VXI-11 byte pipe to one instrument.

    The instance satisfies
    :class:`~scietex.hal.dmm.base.transport.TransportProtocol`. It is closed when
    constructed; :meth:`open` creates the link and :meth:`close` destroys it.
    A protocol failure such as
    :class:`~scietex.hal.dmm.base.errors.FramingError` leaves the link open:
    the next :meth:`query` flushes the stale input before writing, so only a
    broken link needs :meth:`reset`.

    Args:
        host: The instrument's host name or IP address.
        device: The VXI-11 device name, ``inst0`` for the default instrument.
        read_timeout: Default per-query read deadline in seconds.
        max_message_bytes: Largest accepted response, in bytes.
        lock_timeout: VXI-11 lock timeout in seconds.
        portmapper_port: The portmapper's TCP port.

    Attributes:
        is_open (bool): Whether the transport holds a usable open link.
        is_dead (bool): Whether a fatal transfer failure requires a reset.
        host (str): The host the transport connects to.
        device (str): The VXI-11 device name.
    """

    def __init__(  # noqa: PLR0913 - one keyword per connection setting
        self,
        host: str = "192.168.10.5",
        device: str = DEFAULT_DEVICE,
        *,
        read_timeout: float = DEFAULT_READ_TIMEOUT,
        max_message_bytes: int = MAX_MESSAGE_BYTES,
        lock_timeout: float = 10.0,
        portmapper_port: int = 111,
    ) -> None:
        self._host = str(host)
        self._device = str(device)
        self._read_timeout = float(read_timeout)
        self._max_message_bytes = int(max_message_bytes)
        self._lock_timeout = float(lock_timeout)
        self._portmapper_port = int(portmapper_port)
        self._client: _Vxi11Client | None = None
        self._dead = False
        self._lock = asyncio.Lock()

    @property
    def is_open(self) -> bool:
        """Whether the transport holds a usable open link."""
        return self._client is not None and not self._dead

    @property
    def is_dead(self) -> bool:
        """Whether a fatal transfer failure requires a reset."""
        return self._dead

    @property
    def host(self) -> str:
        """The host the transport connects to."""
        return self._host

    @property
    def device(self) -> str:
        """The VXI-11 device name."""
        return self._device

    def _ensure_usable(self) -> None:
        """Raise when the transport is closed or dead."""
        if self._dead:
            raise TransportClosed(
                f"{self._host} ({self._device}) is unusable after a transport "
                "failure; call reset()"
            )
        if self._client is None:
            raise TransportClosed(f"{self._host} ({self._device}) is not open")

    async def open(self) -> None:
        """
        Resolve the core port and create the link.

        Opening an already-open transport is a no-op. Opening a transport whose
        link failed performs the same recovery as :meth:`reset`.

        Raises:
            TransportError: The portmapper or the device refused the link.
        """
        async with self._lock:
            if self.is_open:
                return
            if self._dead or self._client is not None:
                await self._reopen_locked()
                return
            await self._connect_locked()

    async def close(self) -> None:
        """Destroy the link and close the connection. Safe to repeat."""
        async with self._lock:
            await self._close_client()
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
            client = self._client
            if client is None:
                raise TransportClosed(f"{self._host} ({self._device}) is not open")
            try:
                await client.write(_terminate(command))
            except asyncio.CancelledError:
                # The write may have reached the wire: the state is unknown.
                self._dead = True
                raise
            except (Vxi11Error, OSError) as exc:
                self._dead = True
                raise TransportError(
                    f"write to {self._host} ({self._device}) failed: {exc}"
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
            client = self._client
            if client is None:
                raise TransportClosed(f"{self._host} ({self._device}) is not open")
            seconds = self._read_timeout if timeout is None else float(timeout)
            try:
                await self._drain_client(client)
                await client.write(_terminate(command))
            except asyncio.CancelledError:
                # The write may have reached the wire: the state is unknown.
                self._dead = True
                raise
            except (Vxi11Error, OSError) as exc:
                self._dead = True
                raise TransportError(
                    f"write to {self._host} ({self._device}) failed: {exc}"
                ) from exc
            deadline = time.monotonic() + seconds
            try:
                raw = await self._read_until_terminator(client, deadline, seconds)
            except asyncio.CancelledError:
                self._dead = True
                raise
            except TransportTimeout:
                raise
            except (Vxi11Error, OSError) as exc:
                self._dead = True
                raise TransportError(
                    f"read from {self._host} ({self._device}) failed: {exc}"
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
        Destroy the link and create a new one.

        A reset recycles an existing link, so it requires the transport to be
        open or dead. A dead transport must stay reset-able: that is the
        recovery path. A never-opened or cleanly closed transport has nothing to
        reset and raises
        :class:`~scietex.hal.dmm.base.errors.TransportClosed` instead of silently
        opening the link.

        Raises:
            TransportClosed: The transport was never opened or was cleanly
                closed.
            TransportError: The link could not be re-established.
        """
        async with self._lock:
            if self._client is None and not self._dead:
                raise TransportClosed(
                    f"{self._host} ({self._device}) is not open; nothing to reset"
                )
            await self._reopen_locked()

    async def _reopen_locked(self) -> None:
        """Replace the link; caller holds the lock."""
        await self._close_client()
        try:
            await self._connect_locked()
        except BaseException:
            # Keep is_dead meaning "reset still required", so a later open()
            # takes the recovery branch again.
            self._dead = True
            raise
        self._dead = False

    async def _connect_locked(self) -> None:
        """Create the link and translate failures; caller holds the lock."""
        client = _Vxi11Client(
            self._host,
            self._device,
            timeout=self._read_timeout,
            lock_timeout=self._lock_timeout,
            portmapper_port=self._portmapper_port,
        )
        try:
            await client.open()
        except (Vxi11Error, OSError) as exc:
            raise TransportError(
                f"cannot open VXI-11 link to {self._host} ({self._device}): {exc}"
            ) from exc
        self._client = client

    async def _close_client(self) -> None:
        """Destroy the link if one is held; never raise."""
        client, self._client = self._client, None
        if client is None:
            return
        try:
            await client.close()
        except (Vxi11Error, OSError):
            # The link is being discarded either way; a failed destroy means
            # the device already dropped it.
            return

    async def _drain_client(self, client: _Vxi11Client) -> int:
        """Discard queued input until the device has nothing more to send."""
        discarded = 0
        while True:
            try:
                chunk = await asyncio.wait_for(client.read(max_bytes=4096), timeout=0)
            except asyncio.TimeoutError:
                break
            except (Vxi11Error, OSError):
                break
            if not chunk:
                break
            discarded += len(chunk)
        return discarded

    async def _read_until_terminator(
        self, client: _Vxi11Client, deadline: float, seconds: float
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
                    client.read(max_bytes=self._max_message_bytes - total),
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
            f"no response from {self._host} ({self._device}) within {seconds:g}s"
        )
        error.requires_recovery = False
        return error
