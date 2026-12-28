"""Asyncio serial transport over a Linux tty device node.

The transport owns one blocking file descriptor, normally ``/dev/ttyUSB0`` or
``/dev/ttyACM0``, and moves one terminated SCPI message per call. It speaks the
same SCPI framing as the USBTMC transport, so a driver written against
:class:`~scietex.hal.dmm.base.transport.TransportProtocol` works unchanged over
either link.

**The line is configured on open.** The device node is opened raw (no echo, no
canonical processing, no flow control) and set to the configured baud rate,
data bits, parity and stop bits. The UT8806E's RS-232C port defaults to 9600
baud, 8 data bits, no parity, one stop bit.

**Reads are bounded by a deadline.** Unlike the kernel ``usbtmc`` driver, a tty
read is a normal blocking read that ``select()`` can bound. Every read runs on
one worker thread behind one :class:`asyncio.Lock` and is guarded by a
``select()`` deadline, so a silent device costs one timeout instead of wedging
the worker. A timeout does not poison the transport: the next query flushes
stale input before writing, so the raised
:class:`~scietex.hal.dmm.base.errors.TransportTimeout` carries
``requires_recovery = False``.

**One worker, one read in flight.** ``write`` and ``query`` share one
:class:`asyncio.Lock` and one single-thread executor. A query writes its command
and reads the reply inside one critical section, so a response can never pair
with another caller's command and two reads are never outstanding at once.

Classes:
    SerialDevice: The serial transport.

Exports:
    SerialDevice: The serial transport.
"""

from __future__ import annotations

import asyncio
import errno
import os
import select
import termios
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Final, TypeVar

from ..base.errors import (
    FramingError,
    TransportClosed,
    TransportError,
    TransportTimeout,
)
from ..base.transport import MAX_MESSAGE_BYTES
from .framing import split_message

__all__ = ["SerialDevice"]

READ_SIZE: Final = 4096
"""Bytes requested from the kernel per ``os.read`` call."""

DEFAULT_BAUD_RATE: Final = 9600
"""Default line speed, the UT8806E RS-232C power-on setting."""

DEFAULT_READ_TIMEOUT: Final = 6.0
"""Default per-query read deadline in seconds.

The UT8806E takes about 4.8 s for an AC measurement, so the default sits above
that; a serial read is bounded by ``select()`` and does not wedge the endpoint
the way a USBTMC overrun does.
"""

_BAUD_RATES: Final[dict[int, int]] = {
    1200: termios.B1200,
    2400: termios.B2400,
    4800: termios.B4800,
    9600: termios.B9600,
    19200: termios.B19200,
    38400: termios.B38400,
    57600: termios.B57600,
    115200: termios.B115200,
}
"""Supported line speeds mapped to their ``termios`` constants."""

_T = TypeVar("_T")


def _terminate(command: bytes) -> bytes:
    """Append a ``\\n`` terminator when missing; never strip extras."""
    if command.endswith(b"\n"):
        return command
    return command + b"\n"


def _discard_descriptor(submission: asyncio.Future[int]) -> None:
    """Close the descriptor of an abandoned open.

    Attached as a done callback when the task awaiting the open was cancelled:
    the worker still returns a descriptor, and closing it here is not
    cancellable, so a second cancellation cannot leak it.
    """
    if submission.cancelled():
        return
    if submission.exception() is not None:
        # The open failed before it created a descriptor.
        return
    try:
        os.close(submission.result())
    except OSError:
        # The descriptor is being discarded either way; raising from a done
        # callback would only surface as event-loop noise.
        return


class SerialDevice:
    """
    A serial byte pipe to one instrument.

    The instance satisfies
    :class:`~scietex.hal.dmm.base.transport.TransportProtocol`. It is closed when
    constructed; :meth:`open` acquires the descriptor and :meth:`close` releases
    it. A protocol failure such as
    :class:`~scietex.hal.dmm.base.errors.FramingError` leaves the descriptor
    open: the next :meth:`query` flushes the stale input before writing, so only
    a broken descriptor needs :meth:`reset`.

    Args:
        path: The tty device node, such as ``/dev/ttyUSB0``.
        baud_rate: Line speed in bits per second.
        read_timeout: Default per-query read deadline in seconds.
        max_message_bytes: Largest accepted response, in bytes.

    Attributes:
        is_open (bool): Whether the transport holds a usable open descriptor.
        path (str): The device node the transport opens.
    """

    def __init__(
        self,
        path: str | Path = "/dev/ttyUSB0",
        *,
        baud_rate: int = DEFAULT_BAUD_RATE,
        read_timeout: float = DEFAULT_READ_TIMEOUT,
        max_message_bytes: int = MAX_MESSAGE_BYTES,
    ) -> None:
        if baud_rate not in _BAUD_RATES:
            supported = ", ".join(str(rate) for rate in sorted(_BAUD_RATES))
            raise ValueError(
                f"unsupported baud rate {baud_rate}; supported: {supported}"
            )
        self._path = Path(path)
        self._baud_rate = int(baud_rate)
        self._read_timeout = float(read_timeout)
        self._max_message_bytes = int(max_message_bytes)
        self._fd: int | None = None
        self._dead = False
        self._lock = asyncio.Lock()
        self._executor: ThreadPoolExecutor | None = None

    @property
    def is_open(self) -> bool:
        """Whether the transport holds a usable open descriptor."""
        return self._fd is not None and not self._dead

    @property
    def is_dead(self) -> bool:
        """Whether a fatal transfer failure requires a reset."""
        return self._dead

    @property
    def path(self) -> str:
        """The device node the transport opens."""
        return str(self._path)

    @property
    def baud_rate(self) -> int:
        """The line speed the transport configures on open."""
        return self._baud_rate

    def _make_executor(self) -> ThreadPoolExecutor:
        """Build the single-worker executor for this device."""
        return ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix=f"serial-{self._path.name}",
        )

    async def _submit(self, function: Callable[..., _T], *args: object) -> _T:
        """Run one callable on the device's single worker thread."""
        executor = self._executor
        if executor is None:
            raise TransportClosed(f"{self._path} is not open")
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(executor, function, *args)

    def _ensure_usable(self) -> None:
        """Raise when the transport is closed or dead."""
        if self._dead:
            raise TransportClosed(
                f"{self._path} is unusable after a transport failure; call reset()"
            )
        if self._fd is None:
            raise TransportClosed(f"{self._path} is not open")

    async def open(self) -> None:
        """
        Open the device node and configure the line.

        Opening an already-open transport is a no-op. Opening a transport whose
        descriptor failed performs the same recovery as :meth:`reset`.

        Raises:
            TransportError: The node is missing, inaccessible or gone.
        """
        async with self._lock:
            if self.is_open:
                return
            if self._executor is None:
                self._executor = self._make_executor()
            if self._dead or self._fd is not None:
                await self._reopen_locked()
                return
            self._fd = await self._open_node()

    async def close(self) -> None:
        """Close the descriptor and shut the worker down. Safe to repeat."""
        async with self._lock:
            self._close_fd()
            self._dead = False
            executor, self._executor = self._executor, None
            if executor is not None:
                executor.shutdown(wait=False)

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
            fd = self._fd
            if fd is None:
                raise TransportClosed(f"{self._path} is not open")
            try:
                await self._submit(self._write_all, fd, _terminate(command))
            except asyncio.CancelledError:
                # The worker may still be writing: the wire state is unknown.
                self._dead = True
                raise
            except OSError as exc:
                self._dead = True
                raise TransportError(f"write to {self._path} failed: {exc}") from exc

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
            fd = self._fd
            if fd is None:
                raise TransportClosed(f"{self._path} is not open")
            seconds = self._read_timeout if timeout is None else float(timeout)
            try:
                await self._submit(self._drain_fd, fd)
                await self._submit(self._write_all, fd, _terminate(command))
            except asyncio.CancelledError:
                # The worker may still be writing: the wire state is unknown.
                self._dead = True
                raise
            except OSError as exc:
                self._dead = True
                raise TransportError(f"write to {self._path} failed: {exc}") from exc
            deadline = time.monotonic() + seconds
            try:
                raw = await self._submit(
                    self._read_until_terminator, fd, deadline, seconds
                )
            except asyncio.CancelledError:
                self._dead = True
                raise
            except TransportTimeout:
                raise
            except OSError as exc:
                self._dead = True
                raise TransportError(f"read from {self._path} failed: {exc}") from exc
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
        Discard the descriptor and reopen the device.

        A reset recycles an existing connection, so it requires the transport to
        be open or dead. A dead transport must stay reset-able: that is the
        recovery path. A never-opened or cleanly closed transport has nothing to
        reset and raises
        :class:`~scietex.hal.dmm.base.errors.TransportClosed` instead of silently
        opening the device.

        Raises:
            TransportClosed: The transport was never opened or was cleanly
                closed.
            TransportError: The node could not be reopened.
        """
        async with self._lock:
            if self._fd is None and not self._dead:
                raise TransportClosed(f"{self._path} is not open; nothing to reset")
            await self._reopen_locked()

    async def _reopen_locked(self) -> None:
        """Replace the descriptor; caller holds the lock."""
        if self._executor is None:
            self._executor = self._make_executor()
        self._close_fd()
        try:
            self._fd = await self._open_node()
        except BaseException:
            # Keep is_dead meaning "reset still required", so a later open()
            # takes the recovery branch again.
            self._dead = True
            raise
        self._dead = False

    async def _open_node(self) -> int:
        """Open the node, configure the line and translate failures."""
        submission = asyncio.ensure_future(self._submit(self._open_fd, self._baud_rate))
        try:
            return await asyncio.shield(submission)
        except asyncio.CancelledError:
            # The worker still opens the node; close its descriptor from a done
            # callback rather than awaiting, which a second cancellation could
            # abandon.
            submission.add_done_callback(_discard_descriptor)
            raise
        except PermissionError as exc:
            raise TransportError(
                f"permission denied opening {self._path}; add the user to the "
                "dialout group or install a udev rule"
            ) from exc
        except FileNotFoundError as exc:
            raise TransportError(f"serial node {self._path} does not exist") from exc
        except OSError as exc:
            raise TransportError(f"cannot open {self._path}: {exc}") from exc

    def _open_fd(self, baud_rate: int) -> int:
        """Open the node raw and configure the line; runs on the worker thread."""
        fd = os.open(self._path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            self._configure_line(fd, baud_rate)
        except BaseException:
            os.close(fd)
            raise
        return fd

    def _configure_line(self, fd: int, baud_rate: int) -> None:
        """Set raw mode and the line parameters on an open descriptor."""
        attrs = termios.tcgetattr(fd)
        # Raw mode: no echo, no canonical processing, no signal characters.
        attrs[0] = 0  # iflag
        attrs[1] = 0  # oflag
        attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL  # cflag
        attrs[3] = 0  # lflag
        attrs[4] = _BAUD_RATES[baud_rate]  # ispeed
        attrs[5] = _BAUD_RATES[baud_rate]  # ospeed
        attrs[6][termios.VMIN] = 0
        attrs[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSANOW, attrs)

    def _write_all(self, fd: int, data: bytes) -> None:
        """Write ``data`` completely; ``os.write`` may accept it partially."""
        view = memoryview(data)
        while view:
            try:
                written = os.write(fd, view)
            except InterruptedError:
                continue
            if written <= 0:
                raise OSError(errno.EIO, "write returned no bytes")
            view = view[written:]

    def _read_until_terminator(self, fd: int, deadline: float, seconds: float) -> bytes:
        """Read chunks until the first terminator or the deadline expires."""
        chunks: list[bytes] = []
        total = 0
        while total < self._max_message_bytes:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise self._timeout_error(seconds)
            ready, _, _ = select.select([fd], [], [], remaining)
            if not ready:
                raise self._timeout_error(seconds)
            try:
                chunk = os.read(fd, min(READ_SIZE, self._max_message_bytes - total))
            except BlockingIOError:
                continue
            except InterruptedError:
                continue
            if not chunk:
                raise OSError(errno.EIO, "read returned end-of-file")
            chunks.append(chunk)
            total += len(chunk)
            if b"\n" in chunk:
                break
        return b"".join(chunks)

    def _drain_fd(self, fd: int) -> int:
        """Read queued bytes until the descriptor would block; worker thread."""
        discarded = 0
        while True:
            ready, _, _ = select.select([fd], [], [], 0)
            if not ready:
                break
            try:
                chunk = os.read(fd, READ_SIZE)
            except BlockingIOError:
                break
            except InterruptedError:
                continue
            if not chunk:
                break
            discarded += len(chunk)
        return discarded

    def _timeout_error(self, seconds: float) -> TransportTimeout:
        """Build a timeout that requests a flush, not a reset."""
        error = TransportTimeout(f"no response from {self._path} within {seconds:g}s")
        error.requires_recovery = False
        return error

    def _close_fd(self) -> None:
        """Close the descriptor if one is held; never raise."""
        fd, self._fd = self._fd, None
        if fd is None:
            return
        try:
            os.close(fd)
        except OSError:
            # The descriptor is being discarded either way; a failed close means
            # it was already gone, not that the transport stays usable.
            return
