"""Pure codec for the UNI-T UT161E serial protocol.

The meter speaks a small binary framing: ``AB CD <LEN> <payload> <CHK_HI>
<CHK_LO>`` where ``LEN`` counts the payload plus the two checksum bytes and
``CHK`` is the big-endian 16-bit sum of the header and the payload. Commands
carry a one-byte payload; a measurement reply carries fourteen.

Nothing here touches a byte pipe. :func:`build_command` and
:func:`parse_frame` translate between frames, :func:`parse_measurement` turns
one measurement payload into a :class:`Measurement`, and the module tables in
:mod:`~scietex.hal.dmm.unit.ut161.codes` supply the mode, unit and range
mappings. A checksum mismatch means the bytes are not the reply that was asked
for, so it raises
:class:`~scietex.hal.dmm.base.errors.UnexpectedResponse`; a structurally invalid
frame raises :class:`~scietex.hal.dmm.base.errors.FramingError`.

Constants:
    SYNC: The two-byte frame sync ``AB CD``.
    ACK_PAYLOAD: The payload of the acknowledgement reply ``FF 00``.
    MEASUREMENT_LENGTH: The ``LEN`` byte of a measurement frame.

Classes:
    Measurement: One decoded measurement frame.

Functions:
    checksum: The big-endian checksum of a frame body.
    build_command: Encode a one-byte command frame.
    parse_frame: Validate a frame and return its payload.
    is_ack: Whether a payload is the acknowledgement.
    parse_measurement: Decode a fourteen-byte measurement payload.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from ...base.capabilities import MeasurementFunction
from ...base.errors import FramingError, UnexpectedResponse
from .codes import (
    FLAG_AC,
    FLAG_HIGH_VOLTAGE,
    FLAG_HOLD,
    FLAG_LOW_BATTERY,
    FLAG_MANUAL,
    FLAG_MAX,
    FLAG_MIN,
    FLAG_PEAK_MAX,
    FLAG_PEAK_MIN,
    FLAG_REL,
    function_for_mode,
    unit_for_mode,
)

SYNC: Final = b"\xab\xcd"
"""The two-byte frame sync that opens every frame in either direction."""

ACK_PAYLOAD: Final = b"\xff\x00"
"""The payload of the acknowledgement reply that answers every command."""

MEASUREMENT_LENGTH: Final = 0x10
"""The ``LEN`` byte of a measurement frame: fourteen payload bytes plus checksum."""

_PAYLOAD_LENGTH: Final = 14
"""The number of payload bytes in a measurement frame."""

_NCV_MODE: Final = 0x14
"""The NCV mode byte, whose display field carries a proximity level."""

_DECIMAL: Final = re.compile(r"[0-9.]+")
"""Characters a display field may hold once the sign is removed."""


def checksum(body: bytes) -> bytes:
    """
    Compute the frame checksum.

    Args:
        body: The frame from ``AB`` through the last payload byte, without the
            two checksum bytes.

    Returns:
        bytes: The 16-bit big-endian sum, two bytes.
    """
    return (sum(body) & 0xFFFF).to_bytes(2, "big")


def build_command(command: int) -> bytes:
    """
    Encode a one-byte command frame.

    Args:
        command: The command byte, ``0`` through ``255``.

    Returns:
        bytes: The frame ``AB CD 03 <cmd> <chk>``.

    Raises:
        ValueError: The command does not fit in one byte.
    """
    if not 0 <= command <= 0xFF:
        raise ValueError(f"command byte out of range: {command}")
    body = SYNC + b"\x03" + bytes([command])
    return body + checksum(body)


def parse_frame(raw: bytes) -> bytes:
    """
    Validate one frame and return its payload.

    The length byte is checked against the actual length rather than trusted,
    because the CH9329 bridge reuses a fixed buffer in place and leaves stale
    bytes after a short reply.

    Args:
        raw: The complete frame, sync through checksum.

    Returns:
        bytes: The payload between the length byte and the checksum.

    Raises:
        FramingError: The frame is too short, has bad sync, or its length byte
            disagrees with its size.
        UnexpectedResponse: The checksum does not match the body, which means
            the bytes are not the reply that was asked for.
    """
    if len(raw) < 5 or raw[:2] != SYNC:
        raise FramingError(f"not a UT161E frame: {raw!r}")
    if raw[2] != len(raw) - 3:
        raise FramingError(
            f"length byte {raw[2]} disagrees with frame size {len(raw)}: {raw!r}"
        )
    if checksum(raw[:-2]) != raw[-2:]:
        raise UnexpectedResponse(f"checksum mismatch in frame: {raw!r}")
    return raw[3:-2]


def is_ack(payload: bytes) -> bool:
    """
    Return whether a parsed payload is the acknowledgement.

    Args:
        payload: A payload returned by :func:`parse_frame`.

    Returns:
        bool: ``True`` for the ``FF 00`` acknowledgement.
    """
    return payload == ACK_PAYLOAD


@dataclass(frozen=True, slots=True)
class Measurement:
    """
    One decoded measurement frame.

    Attributes:
        mode: The raw mode byte.
        range_index: The range low nibble of the wire range byte.
        display: The seven-character display field as decoded ASCII.
        value: The numeric reading, or ``None`` when the display carries no
            number (overload, all dashes, unrecognised text).
        unit: The unit taken from the mode table, or ``None`` for an unknown
            mode byte.
        function: The measurement function mapped from the mode byte.
        overload: ``True`` on an ``OL`` display, ``False`` on a number, ``None``
            when the display carries neither.
        auto_range: Whether the meter is auto-ranging, from the inverse of the
            manual-range flag.
        bar: The bar-graph segment count, tens digit times ten plus units.
        rel: Whether relative measurement is on.
        hold: Whether display hold is on.
        min_max: ``"MIN"`` or ``"MAX"`` while tracking, else ``None``.
        peak: ``"P-MIN"`` or ``"P-MAX"`` while peak tracking, else ``None``.
        low_battery: Whether the low-battery warning is set.
        high_voltage: Whether the high-voltage warning is set.
        ac: Whether the AC component flag is set.
    """

    mode: int
    range_index: int
    display: str
    value: float | None
    unit: str | None
    function: MeasurementFunction | None
    overload: bool | None
    auto_range: bool | None
    bar: int
    rel: bool
    hold: bool
    min_max: str | None
    peak: str | None
    low_battery: bool
    high_voltage: bool
    ac: bool


def _decode_display(mode: int, display: str) -> tuple[float | None, bool | None]:
    """Return the value and overload state of one display field."""
    text = "".join(display.split())
    if mode == _NCV_MODE:
        if text == "EF":
            return 0.0, False
        if text and all(character == "-" for character in text):
            return float(len(text)), False
    if not text or all(character == "-" for character in text):
        return None, None
    sign = ""
    if text[0] in "+-":
        sign, text = text[0], text[1:]
    if text.replace(".", "") == "OL":
        return None, True
    if not _DECIMAL.fullmatch(text):
        return None, None
    try:
        return float(sign + text), False
    except ValueError:
        return None, None


def parse_measurement(payload: bytes) -> Measurement:
    """
    Decode a fourteen-byte measurement payload.

    An unrecognised display yields ``value=None, overload=None`` rather than a
    fabricated number, so a caller can report "unknown" instead of a wrong
    reading.

    Args:
        payload: The payload returned by :func:`parse_frame` for a measurement
            frame.

    Returns:
        Measurement: The decoded reading.

    Raises:
        ValueError: The payload is not exactly fourteen bytes.
    """
    if len(payload) != _PAYLOAD_LENGTH:
        raise ValueError(
            f"measurement payload must be {_PAYLOAD_LENGTH} bytes, got {len(payload)}"
        )
    mode = payload[0]
    display = payload[2:9].decode("ascii", errors="replace")
    value, overload = _decode_display(mode, display)
    flags1 = payload[11] & 0x0F
    flags2 = payload[12] & 0x0F
    flags3 = payload[13] & 0x0F
    if flags1 & FLAG_MIN:
        min_max: str | None = "MIN"
    elif flags1 & FLAG_MAX:
        min_max = "MAX"
    else:
        min_max = None
    if flags3 & FLAG_PEAK_MIN:
        peak: str | None = "P-MIN"
    elif flags3 & FLAG_PEAK_MAX:
        peak = "P-MAX"
    else:
        peak = None
    return Measurement(
        mode=mode,
        range_index=payload[1] & 0x0F,
        display=display,
        value=value,
        unit=unit_for_mode(mode),
        function=function_for_mode(mode),
        overload=overload,
        auto_range=not bool(flags2 & FLAG_MANUAL),
        bar=payload[9] * 10 + payload[10],
        rel=bool(flags1 & FLAG_REL),
        hold=bool(flags1 & FLAG_HOLD),
        min_max=min_max,
        peak=peak,
        low_battery=bool(flags2 & FLAG_LOW_BATTERY),
        high_voltage=bool(flags2 & FLAG_HIGH_VOLTAGE),
        ac=bool(flags3 & FLAG_AC),
    )
