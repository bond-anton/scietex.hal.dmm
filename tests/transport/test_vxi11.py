"""Tests for the VXI-11 transport, driven through a fake VXI-11 instrument.

The fake answers both the portmapper and the VXI-11 core channel on one
listener: the portmapper reply points at the listener's own port, so the
transport's portmapper lookup and link creation both reach the same server.
"""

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
    from src.scietex.hal.dmm.transport.vxi11 import Vxi11Device
except ImportError:
    from scietex.hal.dmm.base.errors import (
        FramingError,
        TransportClosed,
        TransportError,
        TransportTimeout,
    )
    from scietex.hal.dmm.base.transport import MAX_MESSAGE_BYTES, TransportProtocol
    from scietex.hal.dmm.transport.vxi11 import Vxi11Device

from scietex.vxi11.core import (
    CREATE_LINK,
    DESTROY_LINK,
    DEVICE_READ,
    DEVICE_WRITE,
    RX_END,
)
from scietex.vxi11.portmapper import PMAPPROC_GETPORT
from scietex.vxi11.record import encode_record, read_record
from scietex.vxi11.rpc import MSG_ACCEPTED, REPLY, SUCCESS
from scietex.vxi11.xdr import Packer, Unpacker


def _no_reply(command: bytes) -> bytes | None:
    """Accept a command without answering it."""
    return None


def _reply(xid: int, body: bytes) -> bytes:
    """Build an accepted RPC reply with ``body`` after the reply header."""
    packer = Packer()
    packer.pack_uint(xid)
    packer.pack_uint(REPLY)
    packer.pack_uint(MSG_ACCEPTED)
    packer.pack_uint(0)
    packer.pack_opaque(b"")
    packer.pack_uint(SUCCESS)
    return packer.get_buf() + body


def _call_header(call: bytes) -> tuple[int, int, int]:
    """Return the xid, program and procedure of a call record."""
    unpacker = Unpacker(call)
    xid = unpacker.unpack_uint()
    unpacker.unpack_uint()  # message type
    unpacker.unpack_uint()  # rpc version
    program = unpacker.unpack_uint()
    unpacker.unpack_uint()  # version
    procedure = unpacker.unpack_uint()
    return xid, program, procedure


def _arguments(call: bytes) -> Unpacker:
    """Return an unpacker positioned at the procedure arguments."""
    unpacker = Unpacker(call)
    for _ in range(6):
        unpacker.unpack_uint()
    unpacker.unpack_uint()  # cred flavor
    unpacker.unpack_opaque()  # cred body
    unpacker.unpack_uint()  # verf flavor
    unpacker.unpack_opaque()  # verf body
    return unpacker


class Vxi11Meter:
    """A TCP server that answers the portmapper and the VXI-11 core channel."""

    def __init__(
        self,
        reply_for: Callable[[bytes], bytes | None] | None = None,
        *,
        max_recv_size: int = 1024,
    ) -> None:
        self.commands: list[bytes] = []
        self._reply_for = reply_for or _no_reply
        self._max_recv_size = max_recv_size
        self._server: asyncio.AbstractServer | None = None
        self._writers: list[asyncio.StreamWriter] = []
        self._tasks: list[asyncio.Task[None]] = []
        self.port: int = 0

    async def __aenter__(self) -> "Vxi11Meter":
        await self.start()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.close()

    async def start(self) -> None:
        """Start serving commands on an ephemeral port."""
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        sockets = self._server.sockets
        if not sockets:
            raise RuntimeError("Vxi11Meter server has no listening socket")
        self.port = sockets[0].getsockname()[1]

    async def _handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        self._writers.append(writer)
        self._tasks.append(asyncio.current_task())
        try:
            while True:
                call = await read_record(reader)
                answer = self._answer(call)
                if answer is None:
                    # A silent device: the read never returns, so the
                    # transport's deadline is what ends the call.
                    continue
                writer.write(encode_record(answer))
                await writer.drain()
        except (EOFError, ConnectionError, asyncio.CancelledError):
            return
        finally:
            with contextlib.suppress(OSError):
                writer.close()

    def _answer(self, call: bytes) -> bytes | None:
        xid, _program, procedure = _call_header(call)
        if procedure == PMAPPROC_GETPORT:
            packer = Packer()
            packer.pack_uint(self.port)
            return _reply(xid, packer.get_buf())
        if procedure == CREATE_LINK:
            packer = Packer()
            packer.pack_int(0)
            packer.pack_int(3000)
            packer.pack_uint(0)
            packer.pack_uint(self._max_recv_size)
            return _reply(xid, packer.get_buf())
        if procedure == DEVICE_WRITE:
            args = _arguments(call)
            args.unpack_int()  # link
            args.unpack_uint()  # timeout
            args.unpack_uint()  # lock timeout
            args.unpack_int()  # flags
            data = args.unpack_opaque()
            self.commands.append(data)
            packer = Packer()
            packer.pack_int(0)
            packer.pack_uint(len(data))
            return _reply(xid, packer.get_buf())
        if procedure == DEVICE_READ:
            args = _arguments(call)
            args.unpack_int()  # link
            request_size = args.unpack_uint()
            reply = self._reply_for(b"".join(self.commands))
            if reply is None:
                # A silent device: the read never returns, so the transport's
                # deadline is what ends the call.
                return None
            packer = Packer()
            packer.pack_int(0)
            packer.pack_int(RX_END)
            packer.pack_opaque(reply[:request_size])
            return _reply(xid, packer.get_buf())
        if procedure == DESTROY_LINK:
            packer = Packer()
            packer.pack_int(0)
            return _reply(xid, packer.get_buf())
        packer = Packer()
        packer.pack_int(0)
        return _reply(xid, packer.get_buf())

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
    async with Vxi11Meter(reply_for) as meter:
        device = Vxi11Device(
            "127.0.0.1",
            read_timeout=read_timeout,
            max_message_bytes=max_message_bytes,
            portmapper_port=meter.port,
        )
        await device.open()
        try:
            yield meter, device
        finally:
            await device.close()


def test_vxi11_device_satisfies_the_transport_protocol() -> None:
    """The VXI-11 transport implements the shared transport contract."""
    assert isinstance(Vxi11Device("127.0.0.1"), TransportProtocol)


@pytest.mark.asyncio
async def test_open_and_close_are_idempotent() -> None:
    """Opening and closing twice leaves the transport in the same state."""
    async with Vxi11Meter() as meter:
        device = Vxi11Device("127.0.0.1", portmapper_port=meter.port)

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
    async with Vxi11Meter() as meter:
        device = Vxi11Device("127.0.0.1", portmapper_port=meter.port)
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
        _meter,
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
    meter = Vxi11Meter()
    await meter.start()
    device = Vxi11Device("127.0.0.1", read_timeout=0.1, portmapper_port=meter.port)
    await device.open()
    try:
        with pytest.raises(TransportTimeout):
            await device.query(b":FETCH?")

        # The late reply arrives after the deadline and sits in the link.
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
    device = Vxi11Device("127.0.0.1")
    with pytest.raises(TransportClosed):
        await device.reset()


@pytest.mark.asyncio
async def test_unreachable_host_raises_transport_error() -> None:
    """A refused connection is reported as a transport error."""
    device = Vxi11Device("127.0.0.1", portmapper_port=1)
    with pytest.raises(TransportError, match="cannot open"):
        await device.open()


@pytest.mark.asyncio
async def test_cancelled_query_marks_the_transport_dead() -> None:
    """Cancellation after submission leaves no reply for the next caller."""
    meter = Vxi11Meter()
    await meter.start()
    device = Vxi11Device("127.0.0.1", read_timeout=30.0, portmapper_port=meter.port)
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
