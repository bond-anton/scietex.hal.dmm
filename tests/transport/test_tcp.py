"""Tests for the TCP transport, driven through an asyncio TCP server."""

import asyncio
import contextlib
import time
from collections.abc import Callable
from contextlib import asynccontextmanager

import pytest

try:
    from src.scietex.hal.dmm.base.errors import (
        FramingError,
        TransportClosed,
        TransportError,
        TransportTimeout,
    )
    from src.scietex.hal.dmm.base.transport import MAX_MESSAGE_BYTES, TransportProtocol
    from src.scietex.hal.dmm.transport.tcp import TcpDevice
except ImportError:
    from scietex.hal.dmm.base.errors import (
        FramingError,
        TransportClosed,
        TransportError,
        TransportTimeout,
    )
    from scietex.hal.dmm.base.transport import MAX_MESSAGE_BYTES, TransportProtocol
    from scietex.hal.dmm.transport.tcp import TcpDevice


def _no_reply(command: bytes) -> bytes | None:
    """Accept a command without answering it."""
    return None


class TcpMeter:
    """A TCP server that stands in for an instrument's SCPI socket."""

    def __init__(
        self, reply_for: Callable[[bytes], bytes | None] | None = None
    ) -> None:
        self.commands: list[bytes] = []
        self._reply_for = reply_for or _no_reply
        self._server: asyncio.AbstractServer | None = None
        self._writers: list[asyncio.StreamWriter] = []
        self._tasks: list[asyncio.Task[None]] = []
        self.port: int = 0

    async def __aenter__(self) -> "TcpMeter":
        await self.start()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.close()

    async def start(self) -> None:
        """Start serving commands on an ephemeral port."""
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        sockets = self._server.sockets
        if not sockets:
            raise RuntimeError("TcpMeter server has no listening socket")
        self.port = sockets[0].getsockname()[1]

    async def _handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        self._writers.append(writer)
        self._tasks.append(asyncio.current_task())
        try:
            while True:
                data = await reader.read(4096)
                if not data:
                    return
                self.commands.append(data)
                reply = self._reply_for(data)
                if reply is not None:
                    writer.write(reply)
                    await writer.drain()
        except (ConnectionError, asyncio.CancelledError):
            return
        finally:
            with contextlib.suppress(OSError):
                writer.close()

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
        """Stop serving and close every accepted connection."""
        server, self._server = self._server, None
        if server is not None:
            server.close()
        for writer in self._writers:
            with contextlib.suppress(OSError):
                writer.close()
        self._writers.clear()
        tasks, self._tasks = self._tasks, []
        for task in tasks:
            if task is not None:
                task.cancel()
        for task in tasks:
            if task is not None:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        if server is not None:
            with contextlib.suppress(Exception):
                await server.wait_closed()


@asynccontextmanager
async def connected_device(
    reply_for: Callable[[bytes], bytes | None] | None = None,
    *,
    read_timeout: float = 0.2,
    max_message_bytes: int = MAX_MESSAGE_BYTES,
):
    """Yield a meter and an opened transport connected to it."""
    async with TcpMeter(reply_for) as meter:
        device = TcpDevice(
            "127.0.0.1",
            meter.port,
            read_timeout=read_timeout,
            max_message_bytes=max_message_bytes,
        )
        await device.open()
        try:
            yield meter, device
        finally:
            await device.close()


def test_tcp_device_satisfies_the_transport_protocol() -> None:
    """The TCP transport implements the shared transport contract."""
    assert isinstance(TcpDevice("127.0.0.1", 5025), TransportProtocol)


@pytest.mark.asyncio
async def test_open_and_close_are_idempotent() -> None:
    """Opening and closing twice leaves the transport in the same state."""
    async with TcpMeter() as meter:
        device = TcpDevice("127.0.0.1", meter.port, read_timeout=0.2)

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
    async with TcpMeter() as meter:
        device = TcpDevice("127.0.0.1", meter.port)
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
    """Bytes past the first newline are not payload."""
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
async def test_timeout_does_not_poison_the_transport() -> None:
    """A missing response is bounded by the deadline and the next query works."""
    replies = iter([None, b"9.9\n"])

    def reply_for(command: bytes) -> bytes | None:
        return next(replies)

    async with connected_device(reply_for, read_timeout=0.1) as (_meter, device):
        with pytest.raises(TransportTimeout) as excinfo:
            await device.query(b":FETCH?")

        assert excinfo.value.requires_recovery is False
        assert device.is_dead is False
        assert device.is_open is True

        assert await device.query(b":FETCH?") == b"9.9"


@pytest.mark.asyncio
async def test_stale_input_is_flushed_before_the_next_query() -> None:
    """A late reply to a timed-out query is not read as the next answer."""
    meter = TcpMeter()
    await meter.start()
    device = TcpDevice("127.0.0.1", meter.port, read_timeout=0.1)
    await device.open()
    try:
        with pytest.raises(TransportTimeout):
            await device.query(b":FETCH?")

        # The late reply arrives after the deadline and sits in the socket.
        meter._reply_for = lambda command: b"2.222\n"
        assert await device.query(b":FETCH?") == b"2.222"
    finally:
        await device.close()
        await meter.close()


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

        with pytest.raises(TransportClosed):
            await device.query(b":FETCH?")


@pytest.mark.asyncio
async def test_reset_clears_the_dead_state_and_restores_use() -> None:
    """A framing failure is cleared by reset, then the connection works again."""
    replies = iter([b"1.234", b"9.9\n"])

    def reply_for(command: bytes) -> bytes:
        return next(replies)

    async with connected_device(reply_for, max_message_bytes=5) as (_meter, device):
        with pytest.raises(FramingError):
            await device.query(b":FETCH?")

        assert device.is_dead is True

        await device.reset()

        assert device.is_dead is False
        assert device.is_open is True
        assert await device.query(b":FETCH?") == b"9.9"


@pytest.mark.asyncio
async def test_reset_requires_an_open_or_dead_transport() -> None:
    """A never-opened transport has nothing to reset."""
    device = TcpDevice("127.0.0.1", 5025)
    with pytest.raises(TransportClosed):
        await device.reset()


@pytest.mark.asyncio
async def test_unreachable_host_raises_transport_error() -> None:
    """A refused connection is reported as a transport error."""
    device = TcpDevice("127.0.0.1", 1)
    with pytest.raises(TransportError, match="cannot connect"):
        await device.open()


@pytest.mark.asyncio
async def test_cancelled_query_marks_the_transport_dead() -> None:
    """Cancellation after submission leaves no reply for the next caller."""
    meter = TcpMeter()
    await meter.start()
    device = TcpDevice("127.0.0.1", meter.port, read_timeout=30.0)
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
