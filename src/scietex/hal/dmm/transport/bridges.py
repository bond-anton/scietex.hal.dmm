"""Pick the USB bridge cable that carries the UT161E protocol.

The bridge chip lives in the cable, not in the meter. Two cables exist: a CH9329
(``1a86:e429``), which :class:`~scietex.hal.dmm.transport.ch9329.Ch9329Device`
drives, and a CP2110 (``10c4:ea80``), which the UT161 transport does not support.
Detection names the cable it found instead of leaving the caller with a timeout or
garbage frames from the wrong report layout.

**Supported wins.** A machine with both cables plugged in resolves to the
CH9329: the CH9329 pass runs over the whole list before an unsupported bridge can
raise. Every other HID node is ignored silently.

Classes:
    UnsupportedBridge: A recognised cable that has no UT161 transport.

Exports:
    UnsupportedBridge: A recognised cable that has no UT161 transport.
    find_ut161_transport: A closed CH9329 transport for the first CH9329 cable.
"""

from __future__ import annotations

from pathlib import Path

from ..base.errors import TransportError
from .ch9329 import Ch9329Device
from .hidraw import DEFAULT_SYSFS_ROOT, list_bridges

__all__ = ["UnsupportedBridge", "find_ut161_transport"]

_CH9329_IDS = (0x1A86, 0xE429)
"""The supported USB-HID bridge cable."""

_CP2110_IDS = (0x10C4, 0xEA80)
"""A recognised bridge cable with no UT161 transport."""


class UnsupportedBridge(TransportError):
    """
    A recognised bridge cable that the UT161 transport cannot drive.

    Args:
        path: The hidraw node of the cable.
        kind: The bridge family, such as ``CP2110``.
        vendor_id: The USB vendor ID.
        product_id: The USB product ID.

    Attributes:
        path (str): The hidraw node of the cable.
        kind (str): The bridge family.
        vendor_id (int): The USB vendor ID.
        product_id (int): The USB product ID.
    """

    def __init__(
        self,
        *,
        path: str,
        kind: str,
        vendor_id: int,
        product_id: int,
    ) -> None:
        self.path = path
        self.kind = kind
        self.vendor_id = vendor_id
        self.product_id = product_id
        super().__init__(self._render())

    def __str__(self) -> str:
        """Render the bridge name, its IDs, its node and the remedy."""
        return self._render()

    def _render(self) -> str:
        return (
            f"found {self.kind} ({self.vendor_id:04x}:{self.product_id:04x}) at "
            f"{self.path}; this bridge is not supported by the UT161 transport - "
            "use the CH9329 cable"
        )


def find_ut161_transport(
    *,
    sysfs_root: str | Path = DEFAULT_SYSFS_ROOT,
) -> Ch9329Device:
    """
    Build a closed CH9329 transport for the first supported bridge cable.

    Args:
        sysfs_root: The hidraw class directory. Tests point this at a synthetic
            tree; production uses the kernel one.

    Returns:
        Ch9329Device: A closed transport for the CH9329 node, ready for
            ``await transport.open()``.

    Raises:
        UnsupportedBridge: A CP2110 cable is present and no CH9329 is.
        TransportError: No recognised bridge cable is present.
    """
    bridges = list_bridges(sysfs_root=sysfs_root)
    for bridge in bridges:
        if (bridge.vendor_id, bridge.product_id) == _CH9329_IDS:
            return Ch9329Device(bridge.path)
    for bridge in bridges:
        if (bridge.vendor_id, bridge.product_id) == _CP2110_IDS:
            raise UnsupportedBridge(
                path=bridge.path,
                kind="CP2110",
                vendor_id=bridge.vendor_id,
                product_id=bridge.product_id,
            )
    raise TransportError(
        "no UT161 bridge found; connect a CH9329 cable (1a86:e429) and check "
        "that its hidraw node is listed under /sys/class/hidraw"
    )
