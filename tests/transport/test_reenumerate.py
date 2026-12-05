"""Tests for the USBTMC re-enumeration helpers."""

import asyncio
from pathlib import Path

import pytest

try:
    from src.scietex.hal.dmm.base.errors import TransportError
    from src.scietex.hal.dmm.transport.reenumerate import (
        authorized_path,
        cycle_authorization,
        usbtmc_node,
        wait_for_node,
    )
except ImportError:
    from scietex.hal.dmm.base.errors import TransportError
    from scietex.hal.dmm.transport.reenumerate import (
        authorized_path,
        cycle_authorization,
        usbtmc_node,
        wait_for_node,
    )


def _build_sysfs(root: Path) -> Path:
    """Create a fake sysfs tree and return the device ``authorized`` file."""
    device_dir = root / "devices" / "3-2"
    device_dir.mkdir(parents=True)
    (device_dir / "3-2:1.0").mkdir()
    authorized = device_dir / "authorized"
    authorized.write_bytes(b"1")

    interface_link = root / "class" / "usbmisc" / "usbtmc0" / "device"
    interface_link.parent.mkdir(parents=True)
    interface_link.symlink_to(
        Path("../../../devices/3-2/3-2:1.0"), target_is_directory=True
    )
    return authorized


def test_usbtmc_node_builds_the_default_path() -> None:
    """Index zero is ``/dev/usbtmc0``."""
    assert usbtmc_node() == Path("/dev/usbtmc0")


def test_usbtmc_node_uses_the_requested_index() -> None:
    """The index selects the node number."""
    assert usbtmc_node(2) == Path("/dev/usbtmc2")


def test_authorized_path_resolves_the_device_directory(tmp_path: Path) -> None:
    """The interface symlink's parent is the device directory."""
    expected = _build_sysfs(tmp_path)

    assert authorized_path("/dev/usbtmc0", sysfs_root=tmp_path) == expected


def test_authorized_path_returns_none_without_the_usbmisc_entry(
    tmp_path: Path,
) -> None:
    """A missing tree cannot be resolved, so re-enumeration is unavailable."""
    assert authorized_path("/dev/usbtmc0", sysfs_root=tmp_path) is None


def test_cycle_authorization_writes_zero_then_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The device is deauthorized before it is authorized again."""
    target = tmp_path / "authorized"
    target.write_bytes(b"1")
    writes: list[bytes] = []

    def record(self: Path, data: bytes) -> int:
        writes.append(data)
        return len(data)

    monkeypatch.setattr(Path, "write_bytes", record)

    cycle_authorization(target, settle=0)

    assert writes == [b"0", b"1"]


def test_cycle_authorization_leaves_the_device_authorized(tmp_path: Path) -> None:
    """A real cycle finishes with authorization restored."""
    target = tmp_path / "authorized"
    target.write_bytes(b"0")

    cycle_authorization(target, settle=0)

    assert target.read_bytes() == b"1"


def test_cycle_authorization_retries_a_failed_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed reauthorization is retried so the device is not left off the bus."""
    target = tmp_path / "authorized"
    target.write_bytes(b"1")
    writes: list[bytes] = []
    real_write_bytes = Path.write_bytes

    def flaky(self: Path, data: bytes) -> int:
        writes.append(data)
        if data == b"1" and writes.count(b"1") == 1:
            raise OSError(5, "Input/output error", str(self))
        return real_write_bytes(self, data)

    monkeypatch.setattr(Path, "write_bytes", flaky)

    cycle_authorization(target, settle=0)

    assert writes == [b"0", b"1", b"1"]
    assert target.read_bytes() == b"1"


def test_cycle_authorization_reports_a_sudo_one_liner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A permission failure names the exact command that cycles the device."""
    target = tmp_path / "authorized"
    target.write_bytes(b"1")

    def deny(self: Path, data: bytes) -> int:
        raise PermissionError(13, "Permission denied", str(self))

    monkeypatch.setattr(Path, "write_bytes", deny)

    with pytest.raises(TransportError) as info:
        cycle_authorization(target, settle=0)

    message = str(info.value)
    assert "sudo" in message
    assert str(target) in message


@pytest.mark.asyncio
async def test_wait_for_node_returns_true_for_an_existing_node(
    tmp_path: Path,
) -> None:
    """An existing node is reported immediately."""
    node = tmp_path / "usbtmc0"
    node.touch()

    assert await wait_for_node(node, timeout=0.1, interval=0.01) is True


@pytest.mark.asyncio
async def test_wait_for_node_waits_for_a_late_node(tmp_path: Path) -> None:
    """A node that appears during the wait is still reported."""
    node = tmp_path / "usbtmc0"

    async def create_node() -> None:
        await asyncio.sleep(0.03)
        node.touch()

    task = asyncio.create_task(create_node())

    assert await wait_for_node(node, timeout=1.0, interval=0.005) is True
    await task


@pytest.mark.asyncio
async def test_wait_for_node_times_out(tmp_path: Path) -> None:
    """A node that never appears reports failure at the deadline."""
    assert (
        await wait_for_node(tmp_path / "missing", timeout=0.05, interval=0.005) is False
    )
