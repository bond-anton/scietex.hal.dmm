"""UNI-T UT161E protocol codec and driver.

Modules:
    codes: Mode bytes, flag bits and range tables.
    driver: The generic UT161-family driver.
    frames: Frame builders, frame parser and measurement decoder.
    ut161e: The UT161E model driver and its capability set.

Exports:
    ACK_PAYLOAD: The payload of the acknowledgement reply.
    MEASUREMENT_LENGTH: The length byte of a measurement frame.
    MODE_FUNCTIONS: Measurement function of every mode byte.
    MODE_UNITS: Display unit of every mode byte.
    RANGES_BY_MODE: Fixed range table of every ranged mode byte.
    SYNC: The two-byte frame sync.
    UT161: The generic UT161-family driver.
    UT161E: The UT161E model driver.
    UT161E_CAPABILITIES: The verified capability set of the UT161E.
    Measurement: One decoded measurement frame.
    build_command: Encode a one-byte command frame.
    checksum: The big-endian checksum of a frame body.
    function_for_mode: The measurement function of a mode byte.
    is_ack: Whether a payload is the acknowledgement.
    parse_frame: Validate a frame and return its payload.
    parse_measurement: Decode a fourteen-byte measurement payload.
    range_for_mode: One fixed range of a mode byte by its index.
    unit_for_mode: The display unit of a mode byte.
"""

from __future__ import annotations

from .codes import (
    MODE_FUNCTIONS,
    MODE_UNITS,
    RANGES_BY_MODE,
    function_for_mode,
    range_for_mode,
    unit_for_mode,
)
from .driver import UT161
from .frames import (
    ACK_PAYLOAD,
    MEASUREMENT_LENGTH,
    SYNC,
    Measurement,
    build_command,
    checksum,
    is_ack,
    parse_frame,
    parse_measurement,
)
from .ut161e import UT161E, UT161E_CAPABILITIES

__all__ = [
    "ACK_PAYLOAD",
    "MEASUREMENT_LENGTH",
    "MODE_FUNCTIONS",
    "MODE_UNITS",
    "RANGES_BY_MODE",
    "SYNC",
    "UT161",
    "UT161E",
    "UT161E_CAPABILITIES",
    "Measurement",
    "build_command",
    "checksum",
    "function_for_mode",
    "is_ack",
    "parse_frame",
    "parse_measurement",
    "range_for_mode",
    "unit_for_mode",
]
