"""USB re-enumeration helpers for a wedged ``usbtmc`` node.

The kernel ``usbtmc`` driver returns a response only when the transfer completes.
A read that overruns the kernel timeout wedges the bulk endpoint, and every later
read fails until the device is re-enumerated. The recovery that works on this
host is to power-cycle the USB device through sysfs::

    echo 0 > /sys/bus/usb/devices/3-2/authorized
    sleep 1
    echo 1 > /sys/bus/usb/devices/3-2/authorized

The ``authorized`` file lives on the USB device directory. The ``usbmisc`` class
exposes ``usbtmc0/device`` as a symlink to the *interface* directory
``.../3-2/3-2:1.0``, so the device directory is that target's parent. These
helpers turn the device node into the right sysfs file, cycle it and wait for the
node to come back.

Modules:
    reenumerate: USB re-enumeration for a wedged usbtmc node.

Exports:
    authorized_path: Resolve a usbtmc node's sysfs ``authorized`` file.
    cycle_authorization: Power-cycle one USB device through sysfs.
    usbtmc_node: The device path for one usbtmc index.
    wait_for_node: Wait for a usbtmc node to reappear.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from ..base.errors import TransportError

__all__ = [
    "authorized_path",
    "cycle_authorization",
    "usbtmc_node",
    "wait_for_node",
]


def _node_index(node: str | Path) -> int:
    """Return the numeric suffix of a usbtmc node path, or ``0``."""
    digits = Path(node).name.removeprefix("usbtmc")
    return int(digits) if digits.isdigit() else 0


def usbtmc_node(index: int = 0) -> Path:
    """Return the device path for one ``usbtmc`` index.

    Args:
        index: The kernel-assigned usbtmc index, such as ``0`` for
            ``/dev/usbtmc0``.

    Returns:
        Path: The device node path.
    """
    return Path(f"/dev/usbtmc{index}")


def authorized_path(
    node: str | Path, *, sysfs_root: str | Path = "/sys"
) -> Path | None:
    """
    Resolve the USB device ``authorized`` file that owns a usbtmc node.

    The ``usbmisc`` entry for the node links to the interface directory, so the
    USB device directory is one level up. The ``authorized`` file is a sibling of
    the interface directory inside the device directory.

    Args:
        node: The usbtmc device node, such as ``/dev/usbtmc0``.
        sysfs_root: The sysfs mount point, normally ``/sys``.

    Returns:
        Path | None: The USB device's ``authorized`` file, or ``None`` when the
        ``usbmisc`` symlink cannot be resolved.
    """
    interface = (
        Path(sysfs_root) / "class" / "usbmisc" / f"usbtmc{_node_index(node)}" / "device"
    )
    try:
        target = interface.resolve(strict=True)
    except (OSError, RuntimeError):
        # A missing symlink or a symlink loop means the device is not present,
        # so there is no authorization switch to cycle.
        return None
    return target.parent / "authorized"


def _sudo_hint(path: Path, *, settle: float) -> str:
    """Return a ``sudo`` one-liner that performs the same authorization cycle."""
    return (
        f"permission denied writing {path}; run: "
        f"sudo sh -c 'echo 0 > {path}; sleep {settle:g}; echo 1 > {path}'"
    )


def _write_authorization(path: Path, value: bytes, *, settle: float) -> None:
    """Write one authorization value, translating sysfs failures."""
    try:
        path.write_bytes(value)
    except PermissionError as exc:
        raise TransportError(_sudo_hint(path, settle=settle)) from exc
    except OSError as exc:
        raise TransportError(f"cannot write {path}: {exc}") from exc


def cycle_authorization(path: str | Path, *, settle: float = 1.0) -> None:
    """
    Power-cycle one USB device by clearing and restoring its authorization.

    The device is deauthorized, the caller waits ``settle`` seconds for the
    kernel to tear it down, then it is authorized again so the driver rebinds.

    Args:
        path: The USB device's ``authorized`` file, normally from
            :func:`authorized_path`.
        settle: Seconds to wait between deauthorizing and reauthorizing the
            device.

    Raises:
        TransportError: The authorization file could not be written. A
            permission failure carries the ``sudo`` command that performs the
            same cycle.
    """
    authorized = Path(path)
    _write_authorization(authorized, b"0", settle=settle)
    time.sleep(settle)
    try:
        _write_authorization(authorized, b"1", settle=settle)
    except TransportError:
        # A device left deauthorized is off the bus until the host power-cycles
        # it; retry the restore once before giving up.
        _write_authorization(authorized, b"1", settle=settle)


async def wait_for_node(
    path: str | Path, *, timeout: float = 10.0, interval: float = 0.1
) -> bool:
    """
    Wait until a device node exists again after re-enumeration.

    Args:
        path: The device node to watch, such as ``/dev/usbtmc0``.
        timeout: Maximum seconds to wait.
        interval: Seconds between existence checks.

    Returns:
        bool: ``True`` when the node exists before the deadline, ``False`` when
        the deadline expires first.
    """
    node = Path(path)
    deadline = time.monotonic() + timeout
    while True:
        try:
            if node.exists():
                return True
        except OSError:
            # A transient sysfs error is treated like a missing node; the next
            # poll retries it.
            pass
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(interval)
