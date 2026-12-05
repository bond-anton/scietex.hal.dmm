"""Tests for the raw HID handle and the hidraw lookup, driven through a pty."""

import asyncio
import contextlib
import os
import time
import tty
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

try:
    from src.scietex.hal.dmm.base.errors import TransportClosed, TransportTimeout
    from src.scietex.hal.dmm.transport.hidraw import (
        HidrawBridge,
        HidrawHandle,
        find_hidraw,
        list_bridges,
    )
except ImportError:
    from scietex.hal.dmm.base.errors import TransportClosed, TransportTimeout
    from scietex.hal.dmm.transport.hidraw import (
        HidrawBridge,
        HidrawHandle,
        find_hidraw,
        list_bridges,
    )


class PtyPeer:
    """A pty pair that stands in for a hidraw device node."""

    def __init__(self) -> None:
        self.master_fd, self.slave_fd = os.openpty()
        tty.setraw(self.slave_fd)
        os.set_blocking(self.master_fd, False)
        self.path = os.ttyname(self.slave_fd)

    def close(self) -> None:
        """Close both ends of the pair."""
        for fd in (self.master_fd, self.slave_fd):
            with contextlib.suppress(OSError):
                os.close(fd)


@contextlib.asynccontextmanager
async def opened_handle(peer: PtyPeer, **kwargs: Any) -> AsyncIterator[HidrawHandle]:
    """Yield a handle opened on the peer's slave end."""
    handle = HidrawHandle(peer.path, **kwargs)
    await handle.open()
    try:
        yield handle
    finally:
        await handle.close()


async def read_from_master(master_fd: int, size: int, *, timeout: float = 1.0) -> bytes:
    """Read once from the non-blocking master, polling until data arrives."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            return os.read(master_fd, size)
        except BlockingIOError:
            await asyncio.sleep(0.005)
    raise AssertionError(f"no data from the peer within {timeout:g}s")


def write_uevent(root: Path, name: str, hid_id: str | None) -> None:
    """Create one synthetic sysfs hidraw entry."""
    device = root / name / "device"
    device.mkdir(parents=True)
    lines = ["DRIVER=hid-generic"]
    if hid_id is not None:
        lines.append(f"HID_ID={hid_id}")
    (device / "uevent").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_find_hidraw_finds_a_match(tmp_path: Path) -> None:
    """The matching vendor and product yield the device node path."""
    root = tmp_path / "hidraw"
    write_uevent(root, "hidraw7", "0003:000010C4:0000EA80")

    assert find_hidraw(0x10C4, 0xEA80, sysfs_root=str(root)) == "/dev/hidraw7"


def test_find_hidraw_returns_none_for_a_different_device(tmp_path: Path) -> None:
    """A different vendor or product is not a match."""
    root = tmp_path / "hidraw"
    write_uevent(root, "hidraw7", "0003:00001A86:0000E429")

    assert find_hidraw(0x10C4, 0xEA80, sysfs_root=str(root)) is None


def test_find_hidraw_ignores_malformed_entries(tmp_path: Path) -> None:
    """A torn-down or malformed entry is skipped, not raised on."""
    root = tmp_path / "hidraw"
    (root / "hidraw1").mkdir(parents=True)
    write_uevent(root, "hidraw3", "0003:000010C4")
    write_uevent(root, "hidraw4", "not-a-hid-id")
    write_uevent(root, "hidraw5", None)
    write_uevent(root, "hidraw9", "0003:000010C4:0000EA80")

    assert find_hidraw(0x10C4, 0xEA80, sysfs_root=str(root)) == "/dev/hidraw9"


def test_list_bridges_returns_every_usb_node(tmp_path: Path) -> None:
    """Each USB node yields its node path and parsed vendor/product IDs."""
    root = tmp_path / "hidraw"
    write_uevent(root, "hidraw1", "0003:00001A86:0000E429")
    write_uevent(root, "hidraw7", "0003:000010C4:0000EA80")

    assert list_bridges(sysfs_root=str(root)) == [
        HidrawBridge(path="/dev/hidraw1", vendor_id=0x1A86, product_id=0xE429),
        HidrawBridge(path="/dev/hidraw7", vendor_id=0x10C4, product_id=0xEA80),
    ]


def test_list_bridges_excludes_non_usb_nodes(tmp_path: Path) -> None:
    """A node on another HID bus is not a bridge."""
    root = tmp_path / "hidraw"
    write_uevent(root, "hidraw1", "0005:00001A86:0000E429")
    write_uevent(root, "hidraw2", "0003:00001A86:0000E429")

    assert list_bridges(sysfs_root=str(root)) == [
        HidrawBridge(path="/dev/hidraw2", vendor_id=0x1A86, product_id=0xE429)
    ]


def test_list_bridges_skips_torn_down_entries(tmp_path: Path) -> None:
    """A missing uevent or malformed HID_ID skips only that entry."""
    root = tmp_path / "hidraw"
    (root / "hidraw1").mkdir(parents=True)
    write_uevent(root, "hidraw3", "0003:000010C4")
    write_uevent(root, "hidraw4", "not-a-hid-id")
    write_uevent(root, "hidraw5", None)
    write_uevent(root, "hidraw9", "0003:000010C4:0000EA80")

    assert list_bridges(sysfs_root=str(root)) == [
        HidrawBridge(path="/dev/hidraw9", vendor_id=0x10C4, product_id=0xEA80)
    ]


def test_list_bridges_sorts_by_node_name(tmp_path: Path) -> None:
    """Entries come back in stable node-name order regardless of creation order."""
    root = tmp_path / "hidraw"
    write_uevent(root, "hidraw2", "0003:000010C4:0000EA80")
    write_uevent(root, "hidraw10", "0003:00001A86:0000E429")

    assert [bridge.path for bridge in list_bridges(sysfs_root=str(root))] == [
        "/dev/hidraw10",
        "/dev/hidraw2",
    ]


def test_list_bridges_on_a_missing_root_is_empty(tmp_path: Path) -> None:
    """A root with no class entries yields no bridges."""
    assert list_bridges(sysfs_root=str(tmp_path / "absent")) == []


@pytest.mark.asyncio
async def test_open_and_close_are_idempotent() -> None:
    """Opening and closing twice leaves the handle in the same state."""
    peer = PtyPeer()
    try:
        handle = HidrawHandle(peer.path)

        assert handle.is_open is False

        await handle.open()
        await handle.open()

        assert handle.is_open is True

        await handle.close()
        await handle.close()

        assert handle.is_open is False
    finally:
        peer.close()


@pytest.mark.asyncio
async def test_operations_after_close_raise_transport_closed() -> None:
    """A closed handle rejects every descriptor operation."""
    peer = PtyPeer()
    try:
        handle = HidrawHandle(peer.path)
        await handle.open()
        await handle.close()

        with pytest.raises(TransportClosed):
            await handle.write_report(b"\x00")
        with pytest.raises(TransportClosed):
            await handle.read_report()
        with pytest.raises(TransportClosed):
            await handle.drain()
    finally:
        peer.close()


@pytest.mark.asyncio
async def test_reset_on_a_closed_handle_raises_transport_closed() -> None:
    """A never-opened or cleanly closed handle has nothing to reset."""
    peer = PtyPeer()
    try:
        handle = HidrawHandle(peer.path)

        with pytest.raises(TransportClosed):
            await handle.reset()

        await handle.open()
        await handle.close()

        with pytest.raises(TransportClosed):
            await handle.reset()

        assert handle.is_open is False
    finally:
        peer.close()


@pytest.mark.asyncio
async def test_write_report_reaches_the_peer() -> None:
    """One report write appears unchanged on the peer side."""
    peer = PtyPeer()
    try:
        async with opened_handle(peer) as handle:
            await handle.write_report(b"\x00\x03abc")

            assert await read_from_master(peer.master_fd, 64) == b"\x00\x03abc"
    finally:
        peer.close()


@pytest.mark.asyncio
async def test_write_report_rejects_a_report_over_the_limit() -> None:
    """A report longer than the configured size is a caller error."""
    peer = PtyPeer()
    try:
        async with opened_handle(peer, report_bytes=4) as handle:
            with pytest.raises(ValueError):
                await handle.write_report(b"\x00\x01\x02\x03\x04")

            await handle.write_report(b"\x00\x01\x02\x03")

            assert await read_from_master(peer.master_fd, 64) == b"\x00\x01\x02\x03"
    finally:
        peer.close()


@pytest.mark.asyncio
async def test_read_report_times_out_without_data() -> None:
    """A silent peer raises a timeout that does not poison the handle."""
    peer = PtyPeer()
    try:
        async with opened_handle(peer, timeout=0.05) as handle:
            with pytest.raises(TransportTimeout) as info:
                await handle.read_report()

            assert info.value.requires_recovery is False
            assert handle.is_open is True
    finally:
        peer.close()


@pytest.mark.asyncio
async def test_drain_discards_pending_bytes_and_keeps_the_handle_readable() -> None:
    """Drain reports what it discarded and leaves later input intact."""
    peer = PtyPeer()
    try:
        async with opened_handle(peer, timeout=0.2) as handle:
            os.write(peer.master_fd, b"\x01\x02\x03")
            await asyncio.sleep(0.02)

            assert await handle.drain() == 3
            assert await handle.drain() == 0

            os.write(peer.master_fd, b"\xaa\xbb")

            assert await handle.read_report() == b"\xaa\xbb"
    finally:
        peer.close()
