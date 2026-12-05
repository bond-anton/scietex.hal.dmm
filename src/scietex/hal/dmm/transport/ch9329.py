"""CH9329 USB-HID bridge transport for the UT161E protocol.

The CH9329 cable presents a UART bridge as a raw HID node: one host report
carries one command frame to the meter, one device report carries one reply
back. :class:`Ch9329Device` adds the two framing rules the bridge imposes on top
of :class:`~scietex.hal.dmm.transport.hidraw.HidrawHandle`, and satisfies
:class:`~scietex.hal.dmm.base.transport.TransportProtocol`.

**Host reports carry a length.** The host writes ``00 <len> <frame>``: report ID
zero, then the UART payload length, then the frame. The reply is
``<len> <stream>``: ``report[0]`` is the UART byte count that follows it, and
the stream ends at ``1 + report[0]``. The bridge prepends unread replies, so
that stream may hold several complete frames; the fresh reply is always the
last one. Frame boundaries come from each frame's own ``LEN`` byte, never from
the report size: bytes past ``report[0]`` are stale content from an earlier
transfer, not padding.

**The meter never streams.** Only a reply to a command arrives, and it is the
only expected input. A flush before every write can therefore discard stale
replies and late acks, and can never discard a wanted reply. That flush is what
makes a timed-out request recoverable in place instead of by reset.

**One command at a time.** ``write`` and ``query`` share one
:class:`asyncio.Lock`, so a flush, a write and the following reads form one
critical section and two callers cannot consume each other's replies. The
transport is intended for a single event loop; a lock contended from a second
loop is unsupported.

Classes:
    Ch9329Device: The CH9329 bridge transport.

Exports:
    Ch9329Device: The CH9329 bridge transport.
"""

from __future__ import annotations

import asyncio
import time

from ..base.errors import FramingError, TransportTimeout
from ..base.transport import MAX_MESSAGE_BYTES
from .hidraw import HidrawHandle

__all__ = ["Ch9329Device"]

_FRAME_HEADER = b"\xab\xcd"
"""The first two bytes of every meter frame, in both directions."""


def _split_frames(stream: bytes) -> list[bytes]:
    """
    Split one declared UART stream into its complete frames.

    The bridge may prepend unread replies, so a stream can hold several frames.
    Each frame is ``AB CD LEN payload CHK_HI CHK_LO``; ``LEN`` counts the payload
    plus the two checksum bytes, so the frame is ``LEN + 3`` bytes long. Walking
    stops at the first incomplete frame or the first byte that is not ``AB CD``
    sync.

    Args:
        stream: The bytes declared by ``report[0]``, starting with ``AB CD``.

    Returns:
        list[bytes]: The complete frames in arrival order; the last one is the
            fresh reply. Empty when only a partial first frame has arrived.

    Raises:
        FramingError: A frame declares a length below its two checksum bytes.
    """
    frames: list[bytes] = []
    offset = 0
    while offset + 3 <= len(stream) and stream[offset : offset + 2] == _FRAME_HEADER:
        length = stream[offset + 2]
        if length < 2:
            raise FramingError(
                f"frame length {length} is below its two checksum bytes: "
                f"{stream[offset:]!r}"
            )
        total = length + 3
        if offset + total > len(stream):
            break
        frames.append(stream[offset : offset + total])
        offset += total
    return frames


class Ch9329Device:
    """
    A CH9329 byte pipe to one instrument.

    The instance satisfies
    :class:`~scietex.hal.dmm.base.transport.TransportProtocol`. It is closed when
    constructed; :meth:`open` acquires the node and :meth:`close` releases it.
    A protocol failure such as :class:`~scietex.hal.dmm.base.errors.FramingError`
    leaves the handle open: the next :meth:`query` flushes the stale input before
    writing, so only a broken descriptor needs :meth:`reset`.

    Args:
        path: The hidraw device node, such as ``/dev/hidraw7``.
        handle: An already-built report handle, for tests and for a different
            bridge layer. Pass either ``path`` or ``handle``, not both.
        report_bytes: Largest HID report the node accepts, in bytes. Used only
            when ``path`` is given.
        timeout: Default per-query deadline in seconds. Used only when ``path``
            is given.

    Attributes:
        is_open (bool): Whether the transport holds a usable open node.
        path (str): The device node the transport opens.
    """

    def __init__(
        self,
        path: str | None = None,
        *,
        handle: HidrawHandle | None = None,
        report_bytes: int = 64,
        timeout: float = 1.0,
    ) -> None:
        if handle is not None and path is not None:
            raise ValueError("pass either path or handle, not both")
        if handle is None:
            if path is None:
                raise ValueError("either path or handle is required")
            handle = HidrawHandle(path, report_bytes=report_bytes, timeout=timeout)
        self._handle = handle
        self._report_bytes = handle.report_bytes
        self._lock = asyncio.Lock()

    @property
    def is_open(self) -> bool:
        """Whether the transport holds a usable open node."""
        return self._handle.is_open

    @property
    def path(self) -> str:
        """The device node the transport opens."""
        return self._handle.path

    async def open(self) -> None:
        """
        Open the device node. Safe to call while already open.

        Raises:
            TransportError: The node is missing, inaccessible or gone.
        """
        async with self._lock:
            await self._handle.open()

    async def close(self) -> None:
        """Close the node and shut the worker down. Safe to repeat."""
        async with self._lock:
            await self._handle.close()

    async def write(self, command: bytes) -> None:
        """
        Send one command frame that expects no response.

        Pending input is flushed first: the meter never streams, so anything
        queued is a stale reply or a late ack and cannot be wanted.

        Args:
            command: The complete frame, ``AB CD`` header and checksum included.

        Raises:
            ValueError: The frame does not fit the report payload.
            TransportError: The flush or the write failed.
            TransportClosed: The transport is not open.
        """
        report = self._encode(command)
        async with self._lock:
            await self._handle.drain()
            await self._handle.write_report(report)

    async def query(self, command: bytes, *, timeout: float | None = None) -> bytes:
        """
        Write one command and return exactly one complete frame.

        Stale input is flushed before the write, then reports are read until the
        bytes declared by the first length byte are complete. That stream may
        hold several frames because the bridge prepends unread replies, and the
        newest (last complete) frame is the one returned. A reply may also be
        split across reports or carry stale bytes past the declared stream;
        ``report[0]`` decides where the stream ends.

        Args:
            command: The complete frame, ``AB CD`` header and checksum included.
            timeout: Per-query deadline in seconds, or ``None`` for the
                transport's configured deadline.

        Returns:
            bytes: The complete reply frame, ``AB CD`` and checksum included.

        Raises:
            ValueError: The command does not fit the report payload.
            FramingError: The reply lacks ``AB CD`` or declares an oversized
                frame.
            TransportError: The write or read failed.
            TransportTimeout: The deadline expired.
            TransportClosed: The transport is not open.
        """
        report = self._encode(command)
        seconds = self._handle.timeout if timeout is None else float(timeout)
        deadline = time.monotonic() + seconds
        async with self._lock:
            await self._handle.drain()
            await self._handle.write_report(report)
            buffer = bytearray()
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise self._deadline_error(seconds)
                buffer += await self._handle.read_report(timeout=remaining)
                frame = self._frame_from(buffer)
                if frame is not None:
                    return frame

    async def reset(self) -> None:
        """
        Flush queued input and reopen the node when its descriptor is dead.

        A reset recycles an existing connection: it is allowed on an open
        transport and on one that a failed transfer left dead. A never-opened or
        cleanly closed transport raises
        :class:`~scietex.hal.dmm.base.errors.TransportClosed`.

        Raises:
            TransportError: The flush or the reopen failed.
            TransportClosed: The transport is not open and not dead.
        """
        async with self._lock:
            await self._handle.reset()

    def _encode(self, command: bytes) -> bytes:
        """Wrap a frame in the host report: report ID, length, payload."""
        if len(command) > self._report_bytes - 2:
            raise ValueError(
                f"command of {len(command)} bytes exceeds the "
                f"{self._report_bytes - 2}-byte report payload"
            )
        return b"\x00" + bytes([len(command)]) + command

    def _frame_from(self, buffer: bytes | bytearray) -> bytes | None:
        """
        Return the newest complete frame, or ``None`` when more reports are due.

        ``report[0]`` is the UART byte count, which may span several complete
        frames because the bridge prepends unread replies. The fresh reply is
        the last complete frame in the declared stream. ``None`` means the
        declared bytes have not all arrived yet.
        """
        declared = 1 + buffer[0]
        # Defensive only: report[0] is one byte, so declared is at most 256 and
        # cannot reach the limit. Kept for a widened byte-count field.
        if declared > MAX_MESSAGE_BYTES:
            raise FramingError(
                f"reply declares {declared} bytes, past the "
                f"{MAX_MESSAGE_BYTES}-byte limit"
            )
        if len(buffer) < declared:
            return None
        stream = bytes(buffer[1:declared])
        if len(stream) < 3 or stream[:2] != _FRAME_HEADER:
            raise FramingError(f"reply does not start with AB CD: {stream!r}")
        frames = _split_frames(stream)
        if frames:
            return frames[-1]
        # The sync and length arrived but not the whole first frame: the report
        # was split, so wait for the rest.
        if len(stream) < stream[2] + 3:
            return None
        raise FramingError(f"reply has no complete frame: {stream!r}")

    def _deadline_error(self, seconds: float) -> TransportTimeout:
        """Build a timeout that requests a flush, not a reset."""
        error = TransportTimeout(
            f"no complete frame from {self._handle.path} within {seconds:g}s"
        )
        error.requires_recovery = False
        return error
