"""Asyncio raw-HID descriptor layer over a Linux ``hidraw`` node.

The handle owns one blocking descriptor, normally ``/dev/hidrawN``, and moves
one HID report per call. It knows nothing about a bridge or a meter protocol: it
only reads and writes fixed-size reports and names the failures the transport
contract expects.

**One worker, one operation in flight.** Every descriptor operation runs on one
single-thread executor behind one :class:`asyncio.Lock`, so a report write and a
report read never interleave and ``os.read`` never blocks the event loop.
``select()`` bounds each read, so a silent device costs one timeout instead of
wedging the worker.

**Timeouts realign themselves.** A hidraw node delivers datagrams, not a stream:
a reply that missed its deadline stays queued and would otherwise be read as the
answer to the next command. :meth:`HidrawHandle.drain` discards that stale input
before the next write, so a timeout does not require a reset and the raised
:class:`~scietex.hal.dmm.base.errors.TransportTimeout` carries
``requires_recovery = False``.

Classes:
    HidrawBridge: One USB hidraw node and its vendor/product pair.
    HidrawHandle: The raw-HID report layer.

Exports:
    DEFAULT_SYSFS_ROOT: The kernel hidraw class directory.
    HidrawBridge: One USB hidraw node and its vendor/product pair.
    HidrawHandle: The raw-HID report layer.
    find_hidraw: The node path for one USB vendor/product pair.
    list_bridges: Every USB hidraw node in the class directory.
"""

from __future__ import annotations

import asyncio
import errno
import fcntl
import os
import select
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Final, TypeVar

from ..base.errors import TransportClosed, TransportError, TransportTimeout

__all__ = [
    "DEFAULT_SYSFS_ROOT",
    "HidrawBridge",
    "HidrawHandle",
    "find_hidraw",
    "list_bridges",
]


@dataclass(frozen=True, slots=True)
class HidrawBridge:
    """One USB hidraw node and the IDs the kernel reports for it."""

    path: str
    vendor_id: int
    product_id: int


_DEV_ROOT: Final = "/dev"
"""Directory that holds the character device nodes."""

DEFAULT_SYSFS_ROOT: Final = "/sys/class/hidraw"
"""Directory that holds the kernel hidraw class entries."""

_USB_BUS: Final = 0x0003
"""The ``HID_BUS`` value for USB, as sysfs writes it in ``HID_ID``."""

_T = TypeVar("_T")


def _parse_hid_id(value: str) -> tuple[int, int, int] | None:
    """Parse ``BUS:VENDOR:PRODUCT`` into integers, or ``None`` if malformed."""
    parts = value.split(":")
    if len(parts) != 3:
        return None
    try:
        bus, vendor, product = (int(part, 16) for part in parts)
    except ValueError:
        return None
    return bus, vendor, product


def list_bridges(*, sysfs_root: str | Path = DEFAULT_SYSFS_ROOT) -> list[HidrawBridge]:
    """
    List every USB hidraw node under the hidraw class directory.

    The scan reads ``HID_ID`` from ``<sysfs_root>/hidraw*/device/uevent``. A
    malformed or missing field only skips that entry: a partially torn-down
    device must not abort the listing. Nodes on a non-USB bus are omitted.

    Args:
        sysfs_root: The hidraw class directory. Tests point this at a synthetic
            tree; production uses the kernel one.

    Returns:
        list[HidrawBridge]: The bridges in sorted node-name order, possibly
            empty.
    """
    root = Path(sysfs_root)
    bridges: list[HidrawBridge] = []
    for entry in sorted(root.glob("hidraw*")):
        try:
            uevent = (entry / "device" / "uevent").read_text(
                encoding="utf-8", errors="replace"
            )
        except OSError:
            continue
        for line in uevent.splitlines():
            if not line.startswith("HID_ID="):
                continue
            identifier = _parse_hid_id(line.removeprefix("HID_ID=").strip())
            if identifier is None:
                continue
            bus, vendor, product = identifier
            if bus == _USB_BUS:
                bridges.append(
                    HidrawBridge(
                        path=os.path.join(_DEV_ROOT, entry.name),
                        vendor_id=vendor,
                        product_id=product,
                    )
                )
            # HID_ID appears once per uevent; a duplicate line changes nothing.
            break
    return bridges


def find_hidraw(
    vendor_id: int,
    product_id: int,
    *,
    sysfs_root: str = DEFAULT_SYSFS_ROOT,
) -> str | None:
    """
    Find the hidraw node for one USB vendor/product pair.

    Args:
        vendor_id: The USB vendor ID, such as ``0x10C4``.
        product_id: The USB product ID, such as ``0xEA80``.
        sysfs_root: The hidraw class directory. Tests point this at a synthetic
            tree; production uses the kernel one.

    Returns:
        str | None: ``/dev/<entry name>`` for the first match, or ``None``.
    """
    for bridge in list_bridges(sysfs_root=sysfs_root):
        if bridge.vendor_id == vendor_id and bridge.product_id == product_id:
            return bridge.path
    return None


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


class HidrawHandle:
    """
    A raw HID report pipe to one device node.

    The handle is closed when constructed; :meth:`open` acquires the descriptor
    and :meth:`close` releases it. It carries no protocol knowledge: one call is
    one report in or out. The handle is intended for a single event loop; a lock
    contended from a second loop is unsupported.

    Args:
        path: The hidraw device node.
        report_bytes: Largest report the node accepts, in bytes.
        timeout: Default deadline for one report read, in seconds.

    Attributes:
        is_open (bool): Whether the handle holds a usable descriptor.
    """

    def __init__(
        self,
        path: str,
        *,
        report_bytes: int = 64,
        timeout: float = 1.0,
    ) -> None:
        self._path = Path(path)
        self._report_bytes = int(report_bytes)
        self._timeout = float(timeout)
        self._fd: int | None = None
        self._dead = False
        self._lock = asyncio.Lock()
        self._executor: ThreadPoolExecutor | None = None

    @property
    def is_open(self) -> bool:
        """Whether the handle holds a usable descriptor."""
        return self._fd is not None and not self._dead

    @property
    def path(self) -> str:
        """The device node the handle opens."""
        return str(self._path)

    @property
    def report_bytes(self) -> int:
        """Largest report the node accepts, in bytes."""
        return self._report_bytes

    @property
    def timeout(self) -> float:
        """Default deadline for one report read, in seconds."""
        return self._timeout

    def _make_executor(self) -> ThreadPoolExecutor:
        """Build the single-worker executor for this handle."""
        return ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix=f"hidraw-{self._path.name}",
        )

    async def _submit(self, function: Callable[..., _T], *args: object) -> _T:
        """Run one callable on the handle's single worker thread."""
        executor = self._executor
        if executor is None:
            raise TransportClosed(f"{self._path} is not open")
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(executor, function, *args)

    def _ensure_usable(self) -> None:
        """Raise when the handle is closed or dead."""
        if self._dead:
            raise TransportClosed(
                f"{self._path} is unusable after a transport failure; call reset()"
            )
        if self._fd is None:
            raise TransportClosed(f"{self._path} is not open")

    async def open(self) -> None:
        """
        Open the device node.

        Opening an already-open handle is a no-op. Opening a handle whose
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

    async def write_report(self, data: bytes) -> None:
        """
        Write one HID report.

        A short write is an error, not something to retry: a hidraw report has
        to reach the node in one ``os.write`` or not at all.

        Args:
            data: The complete report, report ID included.

        Raises:
            ValueError: ``data`` is longer than the configured report size.
            TransportError: The write failed.
            TransportClosed: The handle is not open or is dead.
        """
        if len(data) > self._report_bytes:
            raise ValueError(
                f"report of {len(data)} bytes exceeds the "
                f"{self._report_bytes}-byte limit"
            )
        async with self._lock:
            self._ensure_usable()
            fd = self._fd
            if fd is None:
                raise TransportClosed(f"{self._path} is not open")
            try:
                await self._submit(self._write_fd, fd, data)
            except asyncio.CancelledError:
                # The worker may still be writing: the wire state is unknown.
                self._dead = True
                raise
            except OSError as exc:
                self._dead = True
                raise TransportError(f"write to {self._path} failed: {exc}") from exc

    async def read_report(self, *, timeout: float | None = None) -> bytes:
        """
        Read one HID report.

        A read that finds nothing within the deadline raises
        :class:`~scietex.hal.dmm.base.errors.TransportTimeout`; that timeout
        does not poison the handle, because :meth:`drain` discards stale input
        before the next write.

        Args:
            timeout: Per-read deadline in seconds, or ``None`` for the handle's
                configured deadline.

        Returns:
            bytes: The report, at most ``report_bytes`` long.

        Raises:
            TransportError: The descriptor could not be read.
            TransportTimeout: The deadline expired.
            TransportClosed: The handle is not open or is dead.
        """
        seconds = self._timeout if timeout is None else float(timeout)
        async with self._lock:
            self._ensure_usable()
            fd = self._fd
            if fd is None:
                raise TransportClosed(f"{self._path} is not open")
            try:
                data = await self._submit(self._read_fd, fd, seconds)
            except OSError as exc:
                self._dead = True
                raise TransportError(f"read from {self._path} failed: {exc}") from exc
        if data is None:
            raise self._timeout_error(seconds)
        return data

    async def drain(self) -> int:
        """
        Discard every queued input byte without blocking.

        Returns:
            int: The number of discarded bytes.

        Raises:
            TransportError: The descriptor could not be read.
            TransportClosed: The handle is not open or is dead.
        """
        async with self._lock:
            self._ensure_usable()
            fd = self._fd
            if fd is None:
                raise TransportClosed(f"{self._path} is not open")
            try:
                return await self._submit(self._drain_fd, fd)
            except OSError as exc:
                self._dead = True
                raise TransportError(f"drain of {self._path} failed: {exc}") from exc

    async def reset(self) -> None:
        """
        Discard queued input and reopen the node when the descriptor is dead.

        A reset recycles an existing connection, so it requires the handle to be
        open or dead. A never-opened or cleanly closed handle has nothing to
        reset and raises
        :class:`~scietex.hal.dmm.base.errors.TransportClosed` instead of opening
        the node implicitly.

        Raises:
            TransportClosed: The handle was never opened or was cleanly closed.
            TransportError: The drain or the reopen failed.
        """
        async with self._lock:
            if self._fd is None and not self._dead:
                raise TransportClosed(f"{self._path} is not open; nothing to reset")
            await self._reopen_locked()

    def _timeout_error(self, seconds: float) -> TransportTimeout:
        """Build a timeout that requests a drain, not a reset."""
        error = TransportTimeout(f"no report from {self._path} within {seconds:g}s")
        error.requires_recovery = False
        return error

    async def _reopen_locked(self) -> None:
        """Flush a healthy descriptor or replace a dead one; caller holds the lock."""
        if self._executor is None:
            self._executor = self._make_executor()
        if self._fd is not None and not self._dead:
            try:
                await self._submit(self._drain_fd, self._fd)
            except OSError:
                self._dead = True
        if self._fd is not None and not self._dead:
            return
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
        """Open the node and translate descriptor failures."""
        submission = asyncio.ensure_future(self._submit(self._open_fd))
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
                f"permission denied opening {self._path}; install a udev rule "
                'such as SUBSYSTEM=="hidraw", MODE="0660", GROUP="plugdev"'
            ) from exc
        except OSError as exc:
            raise TransportError(f"cannot open {self._path}: {exc}") from exc

    def _open_fd(self) -> int:
        """Open the device node blocking; runs on the worker thread."""
        return os.open(self._path, os.O_RDWR)

    def _write_fd(self, fd: int, data: bytes) -> None:
        """Write one complete report; runs on the worker thread."""
        written = os.write(fd, data)
        if written != len(data):
            raise OSError(
                errno.EIO,
                f"short report write: {written} of {len(data)} bytes",
            )

    def _read_fd(self, fd: int, timeout: float) -> bytes | None:
        """Wait for one report; runs on the worker thread."""
        ready, _, _ = select.select([fd], [], [], timeout)
        if not ready:
            return None
        data = os.read(fd, self._report_bytes)
        if not data:
            raise OSError(errno.EIO, "read returned end-of-file")
        return data

    def _drain_fd(self, fd: int) -> int:
        """Read queued bytes until the descriptor would block; worker thread."""
        flags = fcntl.fcntl(fd, fcntl.F_GETFL)
        fcntl.fcntl(fd, fcntl.F_SETFL, flags | os.O_NONBLOCK)
        discarded = 0
        try:
            while True:
                try:
                    chunk = os.read(fd, self._report_bytes)
                except BlockingIOError:
                    break
                except InterruptedError:
                    continue
                if not chunk:
                    break
                discarded += len(chunk)
        finally:
            fcntl.fcntl(fd, fcntl.F_SETFL, flags)
        return discarded

    def _close_fd(self) -> None:
        """Close the descriptor if one is held; never raise."""
        fd, self._fd = self._fd, None
        if fd is None:
            return
        try:
            os.close(fd)
        except OSError:
            # The descriptor is being discarded either way; a failed close means
            # it was already gone, not that the handle stays usable.
            return
