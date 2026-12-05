"""Asyncio USBTMC transport over the Linux kernel ``usbtmc`` driver.

The transport owns one blocking file descriptor, normally ``/dev/usbtmc0``, and
moves one terminated SCPI message per call. Three device facts shape the
implementation.

**No readiness polling.** ``select()`` and ``poll()`` never report the node as
readable: the kernel only requests the transfer inside a blocking ``os.read()``.
The transport therefore uses no ``select``, no ``poll`` and no non-blocking flag.
Every read runs in a single worker thread and is guarded by an asyncio deadline.

**The user-space guard sits below the kernel timeout.** The kernel aborts a
transfer after roughly five seconds with ``ETIMEDOUT`` (errno 110), and an
overrun wedges the bulk endpoint: every later read fails until the device is
re-enumerated. The default guard is 4.5 s, strictly below the kernel timeout. A
guard expiry marks the transport dead and requests re-enumeration, because the
abandoned kernel read still times out and wedges the endpoint:
:meth:`UsbtmcDevice.reset` power-cycles the device before reopening it. A
timeout is never retried silently.

**Responses are padded past the terminator.** The kernel returns the requested
buffer length, not the message length, and the bytes after the first ``\\n`` are
uninitialised padding. The transport always splits on the first terminator with
:func:`~scietex.hal.dmm.transport.framing.split_message` and discards the tail;
it never assumes the read length equals the message length.

**One worker, one read in flight.** ``write`` and ``query`` share one
:class:`asyncio.Lock` and one single-thread executor. A query writes its command
and reads the reply inside one critical section, so a response can never pair
with another caller's command and two reads are never outstanding at once.

Classes:
    UsbtmcDevice: The USBTMC transport.

Exports:
    UsbtmcDevice: The USBTMC transport.
"""

from __future__ import annotations

import asyncio
import errno
import os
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
from .reenumerate import (
    _node_index,
    authorized_path,
    cycle_authorization,
    wait_for_node,
)

__all__ = ["UsbtmcDevice"]

READ_SIZE: Final = 4096
"""Bytes requested from the kernel per ``os.read`` call."""

DEFAULT_READ_TIMEOUT: Final = 4.5
"""Default user-space deadline, strictly below the ~5 s kernel read timeout."""

_DRAIN_TIMEOUT: Final = 6.0
"""Seconds allowed for an in-flight read to return before a reset gives up."""

_CLOSE_DRAIN_TIMEOUT: Final = 6.0
"""Seconds allowed for an in-flight read to return before a close gives up.

Must exceed the ~5 s kernel read timeout: a close that gives up sooner would
close the descriptor while the kernel transfer is still in flight.
"""

_REENUMERATE_TIMEOUT: Final = 10.0
"""Seconds to wait for the node to reappear after a re-enumeration."""

_DEAD_ERRNOS: Final = frozenset({errno.EIO, errno.ENXIO, errno.ENODEV})
"""Read errors that leave the endpoint unusable until a reset."""

_T = TypeVar("_T")


class _NodeGone(TransportError):
    """The device node disappeared; re-enumeration can restore it."""


class _UnexpectedEof(Exception):
    """The kernel returned end-of-file while a response was pending."""


def _noop() -> None:
    """Return immediately; used as an executor barrier when draining."""


def _terminate(command: bytes) -> bytes:
    """Append a ``\\n`` terminator when missing; never strip extras."""
    if command.endswith(b"\n"):
        return command
    return command + b"\n"


def _discard_descriptor(submission: asyncio.Future[int]) -> None:
    """Close the descriptor of an abandoned open.

    Attached as a done callback when the task awaiting ``_open_node`` was
    cancelled: the worker still returns a descriptor, and closing it here is
    not cancellable, so a second cancellation cannot leak it.
    """
    if submission.cancelled():
        return
    if submission.exception() is not None:
        # The open failed before it created a descriptor.
        return
    try:
        os.close(submission.result())
    except OSError:
        # The transport is discarding this descriptor either way; raising from
        # a done callback would only surface as event-loop noise.
        return


class UsbtmcDevice:
    """
    A USBTMC byte pipe to one instrument.

    The instance satisfies
    :class:`~scietex.hal.dmm.base.transport.TransportProtocol`. It is closed when
    constructed; :meth:`open` acquires the descriptor and :meth:`close` releases
    it. A timeout, EOF or fatal read error marks the transport dead, and every
    call except :meth:`reset` then raises
    :class:`~scietex.hal.dmm.base.errors.TransportClosed`.

    Args:
        path: The usbtmc device node.
        read_timeout: Default per-query read deadline in seconds. Keep it below
            the kernel timeout of about five seconds.
        max_message_bytes: Largest accepted response, in bytes.

    Attributes:
        is_open (bool): Whether the transport holds a usable open descriptor.
        is_dead (bool): Whether a fatal transfer failure requires a reset.
    """

    def __init__(
        self,
        path: str | Path = "/dev/usbtmc0",
        *,
        read_timeout: float = DEFAULT_READ_TIMEOUT,
        max_message_bytes: int = MAX_MESSAGE_BYTES,
    ) -> None:
        self._path = Path(path)
        self._read_timeout = float(read_timeout)
        self._max_message_bytes = int(max_message_bytes)
        self._fd: int | None = None
        self._dead = False
        self._needs_reenumeration = False
        self._lock = asyncio.Lock()
        self._executor: ThreadPoolExecutor | None = self._make_executor()

    @property
    def is_open(self) -> bool:
        """Whether the transport holds a usable open descriptor."""
        return self._fd is not None and not self._dead

    @property
    def is_dead(self) -> bool:
        """Whether a fatal transfer failure requires a reset."""
        return self._dead

    def _make_executor(self) -> ThreadPoolExecutor:
        """Build the single-worker executor for this device."""
        return ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix=f"usbtmc-{_node_index(self._path)}",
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

    def _mark_unusable(self) -> None:
        """Mark the endpoint dead and request re-enumeration on the next reset.

        Used once a command or read has been submitted with an unknown outcome:
        bytes were left on the wire and a wedged endpoint survives a plain
        reopen, so only a power cycle makes it trustworthy again.
        """
        self._dead = True
        self._needs_reenumeration = True

    async def open(self) -> None:
        """
        Open the device node.

        Opening an already-open transport is a no-op. Opening a dead transport
        performs the same recovery as :meth:`reset`, including the power cycle
        when a previous read left the endpoint state unknown.

        Raises:
            TransportError: The node is missing, inaccessible or gone.
        """
        async with self._lock:
            if self.is_open:
                return
            if self._executor is None:
                self._executor = self._make_executor()
            if self._dead or self._needs_reenumeration or self._fd is not None:
                await self._reset_locked(reenumerate=False)
                return
            self._fd = await self._open_node()

    async def close(self) -> None:
        """
        Close the descriptor and shut the worker down. Safe to repeat.

        A read still in flight gets the kernel timeout plus a margin to return.
        When it does not, the descriptor and the worker stay in place and the
        transport is marked dead: closing the descriptor under a blocked read
        would leave the worker holding the device.

        Raises:
            TransportError: A read is still in flight; call :meth:`reset` first.
        """
        async with self._lock:
            if not await self._drain(_CLOSE_DRAIN_TIMEOUT):
                self._dead = True
                raise TransportError(
                    f"{self._path} is still in use by an in-flight read; "
                    "call reset() before closing"
                )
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
                self._mark_unusable()
                raise
            except OSError as exc:
                # A failed or partial write may have left bytes on the wire, so
                # the endpoint state is unknown and only a power cycle helps.
                self._mark_unusable()
                raise TransportError(f"write to {self._path} failed: {exc}") from exc

    async def query(self, command: bytes, *, timeout: float | None = None) -> bytes:
        """
        Write one command and return exactly one response.

        The write and the read happen inside one critical section, so no other
        command can be written between them. The returned bytes exclude the
        trailing terminator and any padding past it.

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
            seconds = self._read_timeout if timeout is None else timeout
            try:
                await self._submit(self._write_all, fd, _terminate(command))
            except asyncio.CancelledError:
                # The worker may still be writing: the wire state is unknown.
                self._mark_unusable()
                raise
            except OSError as exc:
                # A failed or partial write may have left bytes on the wire, so
                # the endpoint state is unknown and only a power cycle helps.
                self._mark_unusable()
                raise TransportError(f"write to {self._path} failed: {exc}") from exc
            # The deadline starts once the command is on the wire, so a slow
            # write cannot shrink the chunk loop's budget below the timeout.
            deadline = time.monotonic() + seconds
            try:
                raw = await asyncio.wait_for(
                    self._submit(self._read_until_terminator, fd, deadline),
                    timeout=seconds,
                )
            except asyncio.CancelledError:
                # The command is on the wire and no response was consumed.
                self._mark_unusable()
                raise
            except (asyncio.TimeoutError, TransportTimeout) as exc:
                # The guard abandons the await, not the kernel read; that read
                # still times out and wedges the endpoint.
                self._mark_unusable()
                raise TransportTimeout(
                    f"no response from {self._path} within {seconds:g}s"
                ) from exc
            except _UnexpectedEof as exc:
                self._mark_unusable()
                raise TransportError(
                    f"{self._path} closed the connection before a response"
                ) from exc
            except OSError as exc:
                if exc.errno == errno.ETIMEDOUT:
                    # The kernel timeout wedges the endpoint; a plain reopen
                    # cannot restore it.
                    self._mark_unusable()
                    raise TransportTimeout(
                        f"the kernel timed out reading {self._path}; the "
                        "endpoint needs a reset and may need re-enumeration"
                    ) from exc
                if exc.errno in _DEAD_ERRNOS:
                    # The descriptor, not just this read, is unusable: opening
                    # the same node again looks healthy while the endpoint is
                    # still wedged.
                    self._mark_unusable()
                    raise TransportError(
                        f"read from {self._path} hit a fatal descriptor error: {exc}"
                    ) from exc
                self._dead = True
                raise TransportError(f"read from {self._path} failed: {exc}") from exc
            if b"\n" not in raw:
                # No terminator means the rest of the message is still coming;
                # the stream cannot be realigned in place, so the unconsumed
                # remainder would be read as the next reply.
                self._mark_unusable()
            payload, _tail = split_message(raw, max_bytes=self._max_message_bytes)
            if payload.startswith(b"#"):
                # A definite-length block can leave unconsumed bytes behind, so
                # the next query would read them as its reply.
                self._mark_unusable()
                raise FramingError(
                    f"definite-length block response is out of scope: {payload!r}"
                )
            return payload

    async def reset(self, *, reenumerate: bool = False) -> None:
        """
        Discard the descriptor and reopen the device.

        A reset recycles an existing connection, so it requires the transport to
        be open or dead. A dead transport must stay reset-able: that is the
        recovery path. A never-opened or cleanly closed transport has nothing to
        reset and raises
        :class:`~scietex.hal.dmm.base.errors.TransportClosed` instead of silently
        opening the device (and power-cycling it).

        Any read still in flight is drained first, so a descriptor is never
        closed while the worker may still be blocked on it.

        Args:
            reenumerate: Whether to power-cycle the USB device before reopening,
                even when the node still exists. A reopen that hits ``ENODEV``,
                or a reset after an abandoned or overrun read, re-enumerates
                regardless of this flag.

        Raises:
            TransportClosed: The transport was never opened or was cleanly
                closed.
            TransportError: The worker did not drain or the node could not be
                reopened.
        """
        async with self._lock:
            if self._fd is None and not self._dead:
                raise TransportClosed(f"{self._path} is not open; nothing to reset")
            await self._reset_locked(reenumerate=reenumerate)

    def _open_fd(self) -> int:
        """Open the device node blocking; runs on the worker thread."""
        return os.open(self._path, os.O_RDWR | os.O_NOCTTY)

    async def _open_node(self) -> int:
        """Open the node and translate descriptor failures."""
        submission = asyncio.ensure_future(self._submit(self._open_fd))
        try:
            fd = await asyncio.shield(submission)
        except asyncio.CancelledError:
            # The worker still opens the node; close its descriptor from a done
            # callback, because awaiting here would let a second cancellation
            # abandon the descriptor.
            submission.add_done_callback(_discard_descriptor)
            raise
        except PermissionError as exc:
            raise TransportError(
                f"permission denied opening {self._path}; install a udev rule "
                'such as SUBSYSTEM=="usbmisc", KERNEL=="usbtmc*", MODE="0660", '
                'GROUP="plugdev"'
            ) from exc
        except FileNotFoundError as exc:
            raise _NodeGone(f"USBTMC node {self._path} does not exist") from exc
        except OSError as exc:
            if exc.errno == errno.ENODEV:
                raise _NodeGone(
                    f"USBTMC node {self._path} is gone (ENODEV); the device was "
                    "disconnected or re-enumerated"
                ) from exc
            raise TransportError(f"cannot open {self._path}: {exc}") from exc
        return fd

    async def _reset_locked(self, *, reenumerate: bool) -> None:
        """Reset while the caller already holds the lock."""
        if self._executor is None:
            self._executor = self._make_executor()
        if not await self._drain(_DRAIN_TIMEOUT):
            raise TransportError(
                f"{self._path} still has a read in flight; cannot reset safely"
            )
        self._close_fd()
        try:
            if reenumerate or self._needs_reenumeration:
                self._fd = await self._recover_and_open()
            else:
                try:
                    self._fd = await self._open_node()
                except _NodeGone:
                    self._fd = await self._recover_and_open()
        except BaseException:
            # A failed reset leaves the endpoint in the state that required it.
            # Keep is_dead meaning "reset required", otherwise a later open()
            # would take the plain-reopen branch on an unusable endpoint.
            self._dead = True
            raise
        self._dead = False
        self._needs_reenumeration = False

    async def _recover_and_open(self) -> int:
        """Power-cycle the USB device, wait for the node and reopen it."""
        authorized = authorized_path(self._path)
        if authorized is None:
            raise TransportError(
                f"cannot resolve the USB device that owns {self._path}; "
                "re-enumeration needs a sysfs usbmisc entry"
            )
        await asyncio.to_thread(cycle_authorization, authorized)
        if not await wait_for_node(self._path, timeout=_REENUMERATE_TIMEOUT):
            raise TransportError(
                f"{self._path} did not reappear after USB re-enumeration"
            )
        return await self._open_node()

    async def _drain(self, timeout: float) -> bool:
        """Wait until no worker task is running, bounded by ``timeout``."""
        executor = self._executor
        if executor is None:
            return True
        loop = asyncio.get_running_loop()
        try:
            await asyncio.wait_for(
                loop.run_in_executor(executor, _noop), timeout=timeout
            )
        except asyncio.TimeoutError:
            return False
        except RuntimeError:
            # The executor was already shut down, so it holds no queued work.
            return True
        return True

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

    def _read_until_terminator(self, fd: int, deadline: float) -> bytes:
        """Read chunks until the first terminator or the message budget is spent."""
        chunks: list[bytes] = []
        total = 0
        while total < self._max_message_bytes:
            if chunks and time.monotonic() >= deadline:
                raise TransportTimeout(
                    f"deadline expired while collecting a response from {self._path}"
                )
            remaining = self._max_message_bytes - total
            chunk = os.read(fd, min(READ_SIZE, remaining))
            if not chunk:
                raise _UnexpectedEof
            chunks.append(chunk)
            total += len(chunk)
            if b"\n" in chunk:
                break
        return b"".join(chunks)
