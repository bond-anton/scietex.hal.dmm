"""Tests for the USBTMC transport, driven through a pty pair."""

import asyncio
import contextlib
import errno
import os
import threading
import time
import tty
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

try:
    from src.scietex.hal.dmm.base.errors import (
        FramingError,
        TransportClosed,
        TransportError,
        TransportTimeout,
    )
    from src.scietex.hal.dmm.base.transport import MAX_MESSAGE_BYTES, TransportProtocol
    from src.scietex.hal.dmm.transport import usbtmc as usbtmc_module
    from src.scietex.hal.dmm.transport.usbtmc import UsbtmcDevice
except ImportError:
    from scietex.hal.dmm.base.errors import (
        FramingError,
        TransportClosed,
        TransportError,
        TransportTimeout,
    )
    from scietex.hal.dmm.base.transport import MAX_MESSAGE_BYTES, TransportProtocol
    from scietex.hal.dmm.transport import usbtmc as usbtmc_module
    from scietex.hal.dmm.transport.usbtmc import UsbtmcDevice


def _no_reply(command: bytes) -> bytes | None:
    """Accept a command without answering it."""
    return None


class PtyMeter:
    """A pty pair that stands in for the usbtmc device node."""

    def __init__(
        self, reply_for: Callable[[bytes], bytes | None] | None = None
    ) -> None:
        self.master_fd, self.slave_fd = os.openpty()
        # Raw mode keeps the padding after a newline in the same read, which is
        # how the kernel usbtmc driver presents a padded response.
        tty.setraw(self.slave_fd)
        os.set_blocking(self.master_fd, False)
        self.path = os.ttyname(self.slave_fd)
        self.commands: list[bytes] = []
        self._reply_for = reply_for or _no_reply
        self._task: asyncio.Task[None] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    async def __aenter__(self) -> "PtyMeter":
        await self.start()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.close()

    async def start(self) -> None:
        """Start serving commands from the master end."""
        self._loop = asyncio.get_running_loop()
        self._task = asyncio.create_task(self._serve())

    async def _serve(self) -> None:
        loop = self._loop
        if loop is None:
            raise RuntimeError("PtyMeter.start() was not awaited")
        readable = asyncio.Event()
        loop.add_reader(self.master_fd, readable.set)
        try:
            while True:
                await readable.wait()
                readable.clear()
                try:
                    data = os.read(self.master_fd, 4096)
                except BlockingIOError:
                    continue
                if not data:
                    return
                self.commands.append(data)
                reply = self._reply_for(data)
                if reply is not None:
                    os.write(self.master_fd, reply)
        finally:
            loop.remove_reader(self.master_fd)

    async def wait_for_commands(
        self, count: int, *, timeout: float = 1.0
    ) -> list[bytes]:
        """Wait until at least ``count`` command chunks have been read."""
        deadline = time.monotonic() + timeout
        while len(self.commands) < count:
            if time.monotonic() >= deadline:
                raise AssertionError(
                    f"expected {count} commands, received {len(self.commands)}"
                )
            await asyncio.sleep(0.005)
        return self.commands

    async def close(self) -> None:
        """Stop serving and close both ends of the pair."""
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        # Closing the master end unblocks any read still pending on the slave.
        for fd in (self.master_fd, self.slave_fd):
            with contextlib.suppress(OSError):
                os.close(fd)


@asynccontextmanager
async def connected_device(
    reply_for: Callable[[bytes], bytes | None] | None = None,
    *,
    read_timeout: float = 0.2,
    max_message_bytes: int = MAX_MESSAGE_BYTES,
):
    """Yield a meter and an opened transport connected to it."""
    async with PtyMeter(reply_for) as meter:
        device = UsbtmcDevice(
            meter.path,
            read_timeout=read_timeout,
            max_message_bytes=max_message_bytes,
        )
        await device.open()
        try:
            yield meter, device
        finally:
            await device.close()


def stub_reenumeration(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[object]:
    """Point re-enumeration at a temp authorized file and record each cycle."""
    authorized = tmp_path / "authorized"
    cycles: list[object] = []
    monkeypatch.setattr(usbtmc_module, "authorized_path", lambda path: authorized)
    monkeypatch.setattr(
        usbtmc_module, "cycle_authorization", lambda path: cycles.append(path)
    )
    return cycles


@pytest.mark.asyncio
async def test_open_and_close_are_idempotent() -> None:
    """Opening and closing twice leaves the transport in the same state."""
    async with PtyMeter() as meter:
        device = UsbtmcDevice(meter.path, read_timeout=0.2)

        assert device.is_open is False

        await device.open()
        await device.open()

        assert device.is_open is True
        assert device.is_dead is False

        await device.close()
        await device.close()

        assert device.is_open is False


@pytest.mark.asyncio
async def test_calls_after_close_raise_transport_closed() -> None:
    """A closed transport rejects every operation except open and close."""
    async with PtyMeter() as meter:
        device = UsbtmcDevice(meter.path)
        await device.open()
        await device.close()

        with pytest.raises(TransportClosed):
            await device.write(b":FETCH?")
        with pytest.raises(TransportClosed):
            await device.query(b":FETCH?")


@pytest.mark.asyncio
async def test_write_appends_the_terminator() -> None:
    """A command without a terminator is sent with exactly one."""
    async with connected_device() as (meter, device):
        await device.write(b":VOLT:DC 10")

        await meter.wait_for_commands(1)

    assert b"".join(meter.commands) == b":VOLT:DC 10\n"


@pytest.mark.asyncio
async def test_write_keeps_an_existing_terminator() -> None:
    """A command that already ends with ``\\n`` is not terminated twice."""
    async with connected_device() as (meter, device):
        await device.write(b":VOLT:DC 10\n")

        await meter.wait_for_commands(1)

    assert b"".join(meter.commands) == b":VOLT:DC 10\n"


@pytest.mark.asyncio
async def test_query_returns_the_payload_without_terminator() -> None:
    """The response excludes its terminator."""
    async with connected_device(lambda command: b"1.234567\n") as (meter, device):
        payload = await device.query(b":MEAS:VOLT:DC?")

        assert payload == b"1.234567"
        assert b"".join(meter.commands) == b":MEAS:VOLT:DC?\n"


@pytest.mark.asyncio
async def test_query_discards_padding_after_the_terminator() -> None:
    """Uninitialised bytes past the first newline are not payload."""
    async with connected_device(lambda command: b"-1.2e-3\n\x02P\xaf") as (
        meter,
        device,
    ):
        payload = await device.query(b":FETCH?")

    assert payload == b"-1.2e-3"


@pytest.mark.asyncio
async def test_query_rejects_a_definite_length_block() -> None:
    """A definite-length block response is out of scope and desynchronises."""
    async with connected_device(lambda command: b"#900000010\n") as (_meter, device):
        with pytest.raises(FramingError, match="block"):
            await device.query(b":FETCH?")

        assert device.is_dead is True


@pytest.mark.asyncio
async def test_timeout_marks_the_transport_dead() -> None:
    """A missing response is never retried silently."""
    meter = PtyMeter()
    await meter.start()
    device = UsbtmcDevice(meter.path, read_timeout=0.1)
    await device.open()
    try:
        with pytest.raises(TransportTimeout):
            await device.query(b":FETCH?")

        assert device.is_dead is True
        assert device.is_open is False

        with pytest.raises(TransportClosed):
            await device.query(b":FETCH?")
        with pytest.raises(TransportClosed):
            await device.write(b":FETCH?")
    finally:
        # Closing the master end releases the worker's blocked read so close()
        # can drain instead of waiting out its timeout.
        await meter.close()
        await device.close()


@pytest.mark.asyncio
async def test_cancelled_query_marks_the_transport_dead() -> None:
    """Cancellation after submission leaves no reply for the next caller."""
    meter = PtyMeter()
    await meter.start()
    device = UsbtmcDevice(meter.path, read_timeout=30.0)
    await device.open()
    try:
        task = asyncio.create_task(device.query(b":FETCH?"))
        await meter.wait_for_commands(1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert device.is_dead is True

        with pytest.raises(TransportClosed):
            await device.query(b":FETCH?")
    finally:
        await meter.close()
        await device.close()


@pytest.mark.asyncio
async def test_close_refuses_to_drop_a_blocked_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Closing under a blocked read keeps the descriptor and asks for a reset."""
    monkeypatch.setattr(usbtmc_module, "_CLOSE_DRAIN_TIMEOUT", 0.05)
    # The abandoned read already requested re-enumeration; a pty has no sysfs
    # device, so stub the power cycle and keep the node path.
    monkeypatch.setattr(usbtmc_module, "authorized_path", lambda path: path)
    monkeypatch.setattr(usbtmc_module, "cycle_authorization", lambda path: None)
    meter = PtyMeter()
    await meter.start()
    device = UsbtmcDevice(meter.path, read_timeout=30.0)
    await device.open()
    try:
        task = asyncio.create_task(device.query(b":FETCH?"))
        await meter.wait_for_commands(1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        fd = device._fd
        assert fd is not None

        with pytest.raises(TransportError, match="reset"):
            await device.close()

        assert device._fd == fd

        # Release the blocked worker, then drain and reopen through reset().
        os.write(meter.master_fd, b"1\n")
        await device.reset()

        assert device.is_open is True
        assert device.is_dead is False
    finally:
        await meter.close()
        with contextlib.suppress(TransportError):
            await device.close()


@pytest.mark.asyncio
async def test_reset_reenumerates_after_a_guard_expiry(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A guard expiry forces a power cycle on the next reset()."""
    authorized = tmp_path / "authorized"
    cycles: list[object] = []

    monkeypatch.setattr(usbtmc_module, "authorized_path", lambda path: authorized)
    monkeypatch.setattr(
        usbtmc_module, "cycle_authorization", lambda path: cycles.append(path)
    )

    meter = PtyMeter()
    await meter.start()
    device = UsbtmcDevice(meter.path, read_timeout=0.05)
    await device.open()
    try:
        with pytest.raises(TransportTimeout):
            await device.query(b":FETCH?")

        assert device._needs_reenumeration is True

        # Release the abandoned kernel read before resetting.
        os.write(meter.master_fd, b"1\n")
        await device.reset()

        assert cycles == [authorized]
        assert device._needs_reenumeration is False
        assert device.is_dead is False
        assert device.is_open is True
    finally:
        await meter.close()
        await device.close()


@pytest.mark.asyncio
async def test_plain_reset_does_not_reenumerate_a_healthy_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A healthy transport reopens without power-cycling the device."""

    def unexpected(*args: object) -> object:
        raise AssertionError("a healthy reset must not re-enumerate")

    monkeypatch.setattr(usbtmc_module, "authorized_path", unexpected)
    monkeypatch.setattr(usbtmc_module, "cycle_authorization", unexpected)

    async with connected_device() as (_meter, device):
        await device.reset()

        assert device.is_open is True


@pytest.mark.asyncio
async def test_missing_terminator_marks_the_transport_dead() -> None:
    """A capped read with no newline desynchronises the stream."""
    replies = iter([b"1.234", b"9.9\n"])

    def reply_for(command: bytes) -> bytes:
        return next(replies)

    async with connected_device(reply_for, max_message_bytes=5) as (_meter, device):
        with pytest.raises(FramingError):
            await device.query(b":FETCH?")

        assert device.is_dead is True
        assert device._needs_reenumeration is True

        with pytest.raises(TransportClosed):
            await device.query(b":FETCH?")


@pytest.mark.asyncio
async def test_terminator_past_the_message_budget_reenumerates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A terminator past the cap leaves a remainder that desynchronises the stream."""
    cycles = stub_reenumeration(monkeypatch, tmp_path)
    meter = PtyMeter(lambda command: b"12345\n")
    await meter.start()
    device = UsbtmcDevice(meter.path, max_message_bytes=5)
    await device.open()
    try:
        with pytest.raises(FramingError, match="terminator"):
            await device.query(b":FETCH?")

        assert device.is_dead is True
        assert device._needs_reenumeration is True

        await device.reset()

        assert cycles == [tmp_path / "authorized"]
        assert device.is_dead is False
        assert device.is_open is True
    finally:
        await meter.close()
        await device.close()


@pytest.mark.asyncio
async def test_reset_clears_the_dead_state_and_restores_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A framing failure forces a power cycle on reset, then the node works again."""
    cycles = stub_reenumeration(monkeypatch, tmp_path)
    replies = iter([b"1.234", b"9.9\n"])

    def reply_for(command: bytes) -> bytes:
        return next(replies)

    async with connected_device(reply_for, max_message_bytes=5) as (_meter, device):
        with pytest.raises(FramingError):
            await device.query(b":FETCH?")

        assert device.is_dead is True
        assert device._needs_reenumeration is True

        await device.reset()

        assert cycles == [tmp_path / "authorized"]
        assert device.is_dead is False
        assert device.is_open is True
        assert await device.query(b":FETCH?") == b"9.9"


@pytest.mark.asyncio
async def test_fatal_read_error_requests_reenumeration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fatal descriptor read error makes only a power cycle trustworthy again."""
    cycles = stub_reenumeration(monkeypatch, tmp_path)
    meter = PtyMeter()
    await meter.start()
    device = UsbtmcDevice(meter.path, read_timeout=5.0)
    await device.open()

    def fatal_read(_device: UsbtmcDevice, fd: int, deadline: float) -> bytes:
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(
        usbtmc_module.UsbtmcDevice, "_read_until_terminator", fatal_read
    )
    try:
        with pytest.raises(TransportError, match="fatal descriptor"):
            await device.query(b":FETCH?")

        assert device.is_dead is True
        assert device._needs_reenumeration is True

        await device.reset()

        assert cycles == [tmp_path / "authorized"]
        assert device.is_open is True
    finally:
        await meter.close()
        await device.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["write", "query"])
async def test_fatal_write_error_requests_reenumeration(
    operation: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed write may have left bytes on the wire, so the endpoint is suspect."""
    cycles = stub_reenumeration(monkeypatch, tmp_path)
    meter = PtyMeter()
    await meter.start()
    device = UsbtmcDevice(meter.path, read_timeout=5.0)
    await device.open()

    def fatal_write(_device: UsbtmcDevice, fd: int, data: bytes) -> None:
        # A partial transfer followed by EIO: the outcome on the wire is unknown.
        os.write(fd, data[:3])
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(usbtmc_module.UsbtmcDevice, "_write_all", fatal_write)
    try:
        request = (
            device.write(b":VOLT:DC 10")
            if operation == "write"
            else device.query(b":FETCH?")
        )
        with pytest.raises(TransportError, match="write"):
            await request

        assert device.is_dead is True
        assert device._needs_reenumeration is True

        await device.reset()

        assert cycles == [tmp_path / "authorized"]
        assert device.is_open is True
    finally:
        await meter.close()
        await device.close()


@pytest.mark.asyncio
async def test_open_recovers_a_dead_transport(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Opening a dead transport re-enumerates instead of taking a plain reopen."""
    cycles = stub_reenumeration(monkeypatch, tmp_path)
    meter = PtyMeter()
    await meter.start()
    device = UsbtmcDevice(meter.path, read_timeout=0.05)
    await device.open()
    try:
        with pytest.raises(TransportTimeout):
            await device.query(b":FETCH?")

        # Release the abandoned kernel read before the reset drains the worker.
        os.write(meter.master_fd, b"1\n")
        assert device.is_dead is True

        await device.open()

        assert cycles == [tmp_path / "authorized"]
        assert device.is_dead is False
        assert device.is_open is True
    finally:
        await meter.close()
        await device.close()


@pytest.mark.asyncio
async def test_failed_reset_keeps_the_transport_dead(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reset that cannot finish still reports a reset as required."""
    authorized = tmp_path / "authorized"

    def failing_cycle(path: object) -> None:
        raise TransportError("cannot write the authorization file")

    monkeypatch.setattr(usbtmc_module, "authorized_path", lambda path: authorized)
    monkeypatch.setattr(usbtmc_module, "cycle_authorization", failing_cycle)

    meter = PtyMeter()
    await meter.start()
    device = UsbtmcDevice(meter.path, read_timeout=5.0)
    await device.open()

    def fatal_read(_device: UsbtmcDevice, fd: int, deadline: float) -> bytes:
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(
        usbtmc_module.UsbtmcDevice, "_read_until_terminator", fatal_read
    )
    try:
        with pytest.raises(TransportError, match="fatal descriptor"):
            await device.query(b":FETCH?")

        with pytest.raises(TransportError, match="cannot write"):
            await device.reset()

        assert device.is_dead is True
        assert device.is_open is False
        assert device._fd is None
        assert device._needs_reenumeration is True

        # A later open() retries the power cycle instead of skipping it.
        with pytest.raises(TransportError, match="cannot write"):
            await device.open()
        assert device.is_dead is True
    finally:
        await meter.close()
        await device.close()


@pytest.mark.asyncio
async def test_cancelled_open_still_closes_the_descriptor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cancelled open must not leak the descriptor the worker still creates."""
    release = threading.Event()
    opened: list[int] = []

    def blocking_open(_device: UsbtmcDevice) -> int:
        release.wait(5.0)
        fd = os.open(os.devnull, os.O_RDONLY)
        opened.append(fd)
        return fd

    monkeypatch.setattr(usbtmc_module.UsbtmcDevice, "_open_fd", blocking_open)

    device = UsbtmcDevice("/dev/usbtmc-test")
    try:
        task = asyncio.create_task(device.open())
        # The worker blocks in _open_fd, so the cancellation always lands on the
        # shield and the cleanup path runs.
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        release.set()

        deadline = time.monotonic() + 2.0
        while not opened and time.monotonic() < deadline:
            await asyncio.sleep(0.01)
        assert opened, "the worker never returned a descriptor"

        while time.monotonic() < deadline:
            try:
                os.fstat(opened[0])
            except OSError:
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("the descriptor of the cancelled open leaked")
    finally:
        release.set()
        await device.close()


@pytest.mark.asyncio
async def test_reset_on_a_closed_transport_raises_transport_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A never-opened or cleanly closed transport has nothing to reset."""

    def unexpected(*args: object) -> object:
        raise AssertionError("a closed reset must not touch the device")

    monkeypatch.setattr(usbtmc_module, "authorized_path", unexpected)
    monkeypatch.setattr(usbtmc_module, "cycle_authorization", unexpected)

    async with PtyMeter() as meter:
        device = UsbtmcDevice(meter.path)

        with pytest.raises(TransportClosed):
            await device.reset()

        await device.open()
        await device.close()

        with pytest.raises(TransportClosed):
            await device.reset()

        assert device.is_open is False


def test_device_satisfies_the_transport_protocol() -> None:
    """The transport is structurally a ``TransportProtocol``."""
    device = UsbtmcDevice("/dev/usbtmc-test")

    assert isinstance(device, TransportProtocol)
