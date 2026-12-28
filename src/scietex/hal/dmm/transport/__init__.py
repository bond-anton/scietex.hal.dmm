"""Byte-level transports for the digital multimeter package.

The subpackage holds the pure framing helpers, the Linux USBTMC transport, the
serial tty transport, the TCP socket transport, the CH9329 USB-HID bridge
transport and the bridge-cable autodetection that move those bytes to and from
one instrument. Importing it opens no device and starts no worker: the
transports acquire both when ``open()`` is awaited.

Modules:
    bridges: Autodetection of the supported UT161 bridge cable.
    ch9329: The CH9329 HID bridge transport over ``/dev/hidrawN``.
    framing: Command encoding and response splitting.
    hidraw: The raw-HID report handle and the hidraw node lookup.
    reenumerate: USB re-enumeration for a wedged usbtmc node.
    serial: The asyncio serial transport over ``/dev/ttyUSB*``.
    tcp: The asyncio TCP transport over a raw SCPI socket.
    usbtmc: The asyncio USBTMC transport over ``/dev/usbtmcN``.
    vxi11: The asyncio VXI-11 transport over the ``scietex.vxi11`` client.

Exports:
    Ch9329Device: The CH9329 bridge transport.
    HidrawBridge: One USB hidraw node and its vendor/product pair.
    HidrawHandle: The raw-HID report handle.
    SerialDevice: The serial transport.
    TcpDevice: The TCP transport.
    UnsupportedBridge: A recognised bridge cable with no UT161 transport.
    UsbtmcDevice: The USBTMC transport.
    Vxi11Device: The VXI-11 transport.
    authorized_path: Resolve a usbtmc node's sysfs ``authorized`` file.
    cycle_authorization: Power-cycle one USB device through sysfs.
    encode_command: Encode a SCPI command and append its terminator.
    find_hidraw: The hidraw node for one USB vendor/product pair.
    find_ut161_transport: A closed CH9329 transport for the first CH9329 cable.
    list_bridges: Every USB hidraw node in the class directory.
    split_message: Split one raw read into the message payload and its tail.
    usbtmc_node: The device path for one usbtmc index.
    wait_for_node: Wait for a usbtmc node to reappear.
"""

from __future__ import annotations

from .bridges import UnsupportedBridge, find_ut161_transport
from .ch9329 import Ch9329Device
from .framing import encode_command, split_message
from .hidraw import HidrawBridge, HidrawHandle, find_hidraw, list_bridges
from .reenumerate import (
    authorized_path,
    cycle_authorization,
    usbtmc_node,
    wait_for_node,
)
from .serial import SerialDevice
from .tcp import TcpDevice
from .usbtmc import UsbtmcDevice
from .vxi11 import Vxi11Device

__all__ = [
    "Ch9329Device",
    "HidrawBridge",
    "HidrawHandle",
    "SerialDevice",
    "TcpDevice",
    "UnsupportedBridge",
    "UsbtmcDevice",
    "Vxi11Device",
    "authorized_path",
    "cycle_authorization",
    "encode_command",
    "find_hidraw",
    "find_ut161_transport",
    "list_bridges",
    "split_message",
    "usbtmc_node",
    "wait_for_node",
]
