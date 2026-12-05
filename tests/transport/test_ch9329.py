"""Tests for the CH9329 HID bridge transport, driven through a pty."""

import asyncio
import contextlib
import os
import time
import tty
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest

try:
    from src.scietex.hal.dmm.base.errors import FramingError, TransportTimeout
    from src.scietex.hal.dmm.base.transport import TransportProtocol
    from src.scietex.hal.dmm.transport import ch9329 as ch9329_module
    from src.scietex.hal.dmm.transport.ch9329 import Ch9329Device
    from src.scietex.hal.dmm.transport.hidraw import HidrawHandle
except ImportError:
    from scietex.hal.dmm.base.errors import FramingError, TransportTimeout
    from scietex.hal.dmm.base.transport import TransportProtocol
    from scietex.hal.dmm.transport import ch9329 as ch9329_module
    from scietex.hal.dmm.transport.ch9329 import Ch9329Device
    from scietex.hal.dmm.transport.hidraw import HidrawHandle


COMMAND = b"\xab\xcd\x03\x5e"
"""One four-byte command frame; the transport does not interpret its payload."""

ACK = b"\xab\xcd\x04\xff\x00\x02\x7b"
"""The seven-byte acknowledgement frame."""

NAME = bytes.fromhex("ab cd 08 55 54 31 36 31 45 03 06")
"""The eleven-byte model-name frame, ``UT161E``."""

MEASUREMENT = bytes.fromhex("ab cd 10 02 30 20 30 2e 30 30 30 36 00 00 30 30 31 03 8f")
"""One nineteen-byte measurement frame, DC V +0.0006."""


def report_for_frames(*frames: bytes) -> bytes:
    """Wrap one or more reply frames in one report under a single byte count."""
    stream = b"".join(frames)
    return bytes([len(stream)]) + stream


def report_for(frame: bytes) -> bytes:
    """Wrap a reply frame the way the bridge presents it to the host."""
    return report_for_frames(frame)


class PtyBridge:
    """A pty pair that stands in for the CH9329 bridge."""

    def __init__(
        self,
        replies: list[bytes | None] | None = None,
        *,
        split_at: int | None = None,
    ) -> None:
        self.master_fd, self.slave_fd = os.openpty()
        tty.setraw(self.slave_fd)
        os.set_blocking(self.master_fd, False)
        self.path = os.ttyname(self.slave_fd)
        self.commands: list[bytes] = []
        self._replies = list(replies or [])
        self._split_at = split_at
        self._task: asyncio.Task[None] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    async def __aenter__(self) -> "PtyBridge":
        self._loop = asyncio.get_running_loop()
        self._task = asyncio.create_task(self._serve())
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        for fd in (self.master_fd, self.slave_fd):
            with contextlib.suppress(OSError):
                os.close(fd)

    async def _serve(self) -> None:
        loop = self._loop
        if loop is None:
            raise RuntimeError("PtyBridge was not entered")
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
                reply = self._replies.pop(0) if self._replies else None
                if reply is not None:
                    await self._write_reply(reply)
        finally:
            loop.remove_reader(self.master_fd)

    async def _write_reply(self, frame: bytes) -> None:
        report = report_for(frame)
        if self._split_at is None:
            os.write(self.master_fd, report)
            return
        os.write(self.master_fd, report[: self._split_at])
        await asyncio.sleep(0.02)
        os.write(self.master_fd, report[self._split_at :])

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


@asynccontextmanager
async def opened_device(
    replies: list[bytes | None] | None = None,
    *,
    timeout: float = 1.0,
    split_at: int | None = None,
) -> AsyncIterator[tuple[PtyBridge, Ch9329Device]]:
    """Yield a bridge and a device opened on it."""
    async with PtyBridge(replies, split_at=split_at) as peer:
        device = Ch9329Device(peer.path, timeout=timeout)
        await device.open()
        try:
            yield peer, device
        finally:
            await device.close()


@pytest.mark.asyncio
async def test_write_sends_a_length_prefixed_report() -> None:
    """A command goes out as report ID 0, payload length, then the frame."""
    async with opened_device([None]) as (peer, device):
        await device.write(COMMAND)

        await peer.wait_for_commands(1)

    assert b"".join(peer.commands) == b"\x00\x04" + COMMAND


@pytest.mark.asyncio
async def test_write_rejects_a_command_over_the_report_payload() -> None:
    """A frame that cannot fit report ID and length is a caller error."""
    device = Ch9329Device("/dev/hidraw-unused", report_bytes=8)

    with pytest.raises(ValueError):
        await device.write(b"x" * 7)


@pytest.mark.asyncio
async def test_handle_injection_is_delegated() -> None:
    """A caller-supplied handle owns open, close and the node state."""
    async with PtyBridge() as peer:
        handle = HidrawHandle(peer.path)
        device = Ch9329Device(handle=handle)

        assert device.is_open is False

        await device.open()
        assert device.is_open is True
        assert handle.is_open is True

        await device.close()
        assert device.is_open is False
        assert handle.is_open is False


@pytest.mark.asyncio
async def test_query_returns_the_frame() -> None:
    """One command yields the complete reply frame, header and checksum included."""
    async with opened_device([MEASUREMENT]) as (peer, device):
        assert await device.query(COMMAND) == MEASUREMENT

    assert b"".join(peer.commands) == b"\x00\x04" + COMMAND


@pytest.mark.asyncio
async def test_query_assembles_a_split_reply() -> None:
    """A reply spread across two reports is reassembled by its length byte."""
    async with opened_device([MEASUREMENT], split_at=3) as (_peer, device):
        assert await device.query(COMMAND) == MEASUREMENT


@pytest.mark.asyncio
async def test_query_returns_the_last_frame_of_a_multi_frame_report() -> None:
    """A stale name frame prepended to the measurement is not returned."""
    async with opened_device([NAME + MEASUREMENT]) as (_peer, device):
        assert await device.query(COMMAND) == MEASUREMENT


@pytest.mark.asyncio
async def test_query_returns_the_frame_after_an_ack() -> None:
    """An acknowledgement prepended to the measurement is not returned."""
    async with opened_device([ACK + MEASUREMENT]) as (_peer, device):
        assert await device.query(COMMAND) == MEASUREMENT


@pytest.mark.asyncio
async def test_query_returns_the_second_frame_of_a_split_multi_frame_report() -> None:
    """A multi-frame report split mid-second-frame yields the fresh second frame."""
    async with opened_device([NAME + MEASUREMENT], split_at=20) as (_peer, device):
        assert await device.query(COMMAND) == MEASUREMENT


@pytest.mark.asyncio
async def test_query_times_out_without_an_answer() -> None:
    """A silent bridge raises a timeout that keeps the transport open."""
    async with opened_device([None], timeout=0.05) as (_peer, device):
        with pytest.raises(TransportTimeout) as info:
            await device.query(COMMAND)

        assert info.value.requires_recovery is False
        assert device.is_open is True


@pytest.mark.asyncio
async def test_query_flushes_a_stale_reply_before_writing() -> None:
    """Input queued before a query is discarded, not returned as its reply."""
    async with opened_device([ACK]) as (peer, device):
        os.write(peer.master_fd, report_for(MEASUREMENT))
        await asyncio.sleep(0.02)

        assert await device.query(COMMAND) == ACK


@pytest.mark.asyncio
async def test_query_rejects_a_reply_without_the_header() -> None:
    """A reply missing ``AB CD`` is a framing failure."""
    async with opened_device([b"\x00\x00\x02\x7b"]) as (_peer, device):
        with pytest.raises(FramingError, match="AB CD"):
            await device.query(COMMAND)


@pytest.mark.asyncio
async def test_query_rejects_an_oversized_declared_length(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A declared frame past the message budget is rejected before reading on."""
    monkeypatch.setattr(ch9329_module, "MAX_MESSAGE_BYTES", 8)

    async with opened_device([b"\xab\xcd" + b"\x00" * 10]) as (_peer, device):
        with pytest.raises(FramingError, match="limit"):
            await device.query(COMMAND)


@pytest.mark.asyncio
async def test_reset_after_a_timeout_lets_the_next_query_succeed() -> None:
    """A timeout leaves a stale reply behind; reset flushes it."""
    async with opened_device([None, ACK], timeout=0.05) as (peer, device):
        with pytest.raises(TransportTimeout):
            await device.query(COMMAND)

        assert device.is_open is True

        os.write(peer.master_fd, report_for(MEASUREMENT))
        await asyncio.sleep(0.02)

        await device.reset()

        assert await device.query(COMMAND, timeout=1.0) == ACK
        assert device.is_open is True


def test_device_satisfies_the_transport_protocol() -> None:
    """The transport is structurally a ``TransportProtocol``."""
    device = Ch9329Device("/dev/hidraw-test")

    assert isinstance(device, TransportProtocol)
