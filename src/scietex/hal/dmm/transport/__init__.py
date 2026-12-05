"""Byte-level transports for the digital multimeter package.

The subpackage holds the pure framing helpers, the Linux USBTMC transport and
the CH9329 USB-HID bridge transport that move those bytes to and from one
instrument. Importing it opens no device and starts no worker: the transports
acquire both when ``open()`` is awaited.

Modules:
    ch9329: The CH9329 HID bridge transport over ``/dev/hidrawN``.
    framing: Command encoding and response splitting.
    hidraw: The raw-HID report handle and the hidraw node lookup.
    reenumerate: USB re-enumeration for a wedged usbtmc node.
    usbtmc: The asyncio USBTMC transport over ``/dev/usbtmcN``.

Exports:
    Ch9329Device: The CH9329 bridge transport.
    HidrawHandle: The raw-HID report handle.
    UsbtmcDevice: The USBTMC transport.
    authorized_path: Resolve a usbtmc node's sysfs ``authorized`` file.
    cycle_authorization: Power-cycle one USB device through sysfs.
    encode_command: Encode a SCPI command and append its terminator.
    find_hidraw: The hidraw node for one USB vendor/product pair.
    split_message: Split one raw read into the message payload and its tail.
    usbtmc_node: The device path for one usbtmc index.
    wait_for_node: Wait for a usbtmc node to reappear.
"""

from __future__ import annotations

from .ch9329 import Ch9329Device
from .framing import encode_command, split_message
from .hidraw import HidrawHandle, find_hidraw
from .reenumerate import (
    authorized_path,
    cycle_authorization,
    usbtmc_node,
    wait_for_node,
)
from .usbtmc import UsbtmcDevice

__all__ = [
    "Ch9329Device",
    "HidrawHandle",
    "UsbtmcDevice",
    "authorized_path",
    "cycle_authorization",
    "encode_command",
    "find_hidraw",
    "split_message",
    "usbtmc_node",
    "wait_for_node",
]
