"""Tests for UT161 bridge-cable autodetection, driven through a fake sysfs tree."""

from pathlib import Path

import pytest

try:
    from src.scietex.hal.dmm.base.errors import TransportError
    from src.scietex.hal.dmm.transport.bridges import (
        UnsupportedBridge,
        find_ut161_transport,
    )
except ImportError:
    from scietex.hal.dmm.base.errors import TransportError
    from scietex.hal.dmm.transport.bridges import (
        UnsupportedBridge,
        find_ut161_transport,
    )


def write_uevent(root: Path, name: str, hid_id: str | None) -> None:
    """Create one synthetic sysfs hidraw entry."""
    device = root / name / "device"
    device.mkdir(parents=True)
    lines = ["DRIVER=hid-generic"]
    if hid_id is not None:
        lines.append(f"HID_ID={hid_id}")
    (device / "uevent").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_ch9329_bridge_yields_a_closed_transport(tmp_path: Path) -> None:
    """The supported cable resolves to a closed transport on its node."""
    root = tmp_path / "hidraw"
    write_uevent(root, "hidraw7", "0003:00001A86:0000E429")

    transport = find_ut161_transport(sysfs_root=str(root))

    assert transport.path == "/dev/hidraw7"
    assert transport.is_open is False


def test_cp2110_bridge_raises_a_named_error(tmp_path: Path) -> None:
    """The unsupported cable reports its family, IDs, node and the remedy."""
    root = tmp_path / "hidraw"
    write_uevent(root, "hidraw7", "0003:000010C4:0000EA80")

    with pytest.raises(UnsupportedBridge) as info:
        find_ut161_transport(sysfs_root=str(root))

    error = info.value
    assert error.path == "/dev/hidraw7"
    assert error.kind == "CP2110"
    assert error.vendor_id == 0x10C4
    assert error.product_id == 0xEA80
    message = str(error)
    assert "CP2110" in message
    assert "10c4:ea80" in message
    assert "/dev/hidraw7" in message
    assert "use the CH9329 cable" in message


def test_supported_bridge_wins_when_both_are_plugged_in(tmp_path: Path) -> None:
    """A CP2110 sorted first does not shadow a connected CH9329."""
    root = tmp_path / "hidraw"
    write_uevent(root, "hidraw1", "0003:000010C4:0000EA80")
    write_uevent(root, "hidraw7", "0003:00001A86:0000E429")

    assert find_ut161_transport(sysfs_root=str(root)).path == "/dev/hidraw7"


def test_unrelated_hid_node_raises_a_plain_transport_error(tmp_path: Path) -> None:
    """An unrelated HID device is not reported as an unsupported bridge."""
    root = tmp_path / "hidraw"
    write_uevent(root, "hidraw3", "0003:0000046D:0000C52B")

    with pytest.raises(TransportError) as info:
        find_ut161_transport(sysfs_root=str(root))

    assert not isinstance(info.value, UnsupportedBridge)
    assert "1a86:e429" in str(info.value)


def test_missing_root_raises_a_plain_transport_error(tmp_path: Path) -> None:
    """No hidraw entries at all names the cable to connect."""
    with pytest.raises(TransportError) as info:
        find_ut161_transport(sysfs_root=str(tmp_path / "absent"))

    assert not isinstance(info.value, UnsupportedBridge)
    assert "1a86:e429" in str(info.value)
