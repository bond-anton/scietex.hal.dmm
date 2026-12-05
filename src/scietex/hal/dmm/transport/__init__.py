"""SCPI transport helpers for the digital multimeter package.

The subpackage holds the pure byte-level framing helpers and the Linux USBTMC
transport that moves those bytes to and from one instrument. Importing it opens
no device and starts no worker: the transport acquires both when ``open()`` is
awaited.

Modules:
    framing: Command encoding and response splitting.
    reenumerate: USB re-enumeration for a wedged usbtmc node.
    usbtmc: The asyncio USBTMC transport over ``/dev/usbtmcN``.

Exports:
    UsbtmcDevice: The USBTMC transport.
    authorized_path: Resolve a usbtmc node's sysfs ``authorized`` file.
    cycle_authorization: Power-cycle one USB device through sysfs.
    encode_command: Encode a SCPI command and append its terminator.
    split_message: Split one raw read into the message payload and its tail.
    usbtmc_node: The device path for one usbtmc index.
    wait_for_node: Wait for a usbtmc node to reappear.
"""

from __future__ import annotations

from .framing import encode_command, split_message
from .reenumerate import (
    authorized_path,
    cycle_authorization,
    usbtmc_node,
    wait_for_node,
)
from .usbtmc import UsbtmcDevice

__all__ = [
    "UsbtmcDevice",
    "authorized_path",
    "cycle_authorization",
    "encode_command",
    "split_message",
    "usbtmc_node",
    "wait_for_node",
]
