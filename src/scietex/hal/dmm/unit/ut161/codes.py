"""Mode bytes, flag bits and range tables of the UNI-T UT161E.

The meter reports its reading as a raw mode byte plus a range index; neither is
self-describing. The tables here turn the two into a measurement function, a
unit and a fixed range. A decoder must therefore never read the unit out of the
display text; the table is authoritative.

Every mode byte in the protocol deck is listed, including the ones the
:class:`~scietex.hal.dmm.base.capabilities.MeasurementFunction` enum cannot
name (duty, hFE, NCV) and the modes the UT161E does not implement. Lookups
tolerate an unknown byte by returning ``None`` so a newer firmware cannot crash
the driver.

The DC/AC current range tables omit index 0: the deck only documents the 20 A
rung as index 1, so a reading at index 0 resolves to no range rather than a
guessed full scale.

Constants:
    MODE_FUNCTIONS: Measurement function of every mode byte.
    MODE_UNITS: Display unit of every mode byte.
    RANGES_BY_MODE: Fixed range table of every ranged mode byte.
    AUTO_RANGE_MODES: Mode bytes whose dialed function has auto-range.
    AUTO_ONLY_MODES: Mode bytes whose range is always automatic.
    FLAG_REL: flags1 bit 0, relative measurement.
    FLAG_HOLD: flags1 bit 1, display hold.
    FLAG_MIN: flags1 bit 2, minimum tracking.
    FLAG_MAX: flags1 bit 3, maximum tracking.
    FLAG_HIGH_VOLTAGE: flags2 bit 0, high-voltage warning.
    FLAG_LOW_BATTERY: flags2 bit 1, low-battery warning.
    FLAG_MANUAL: flags2 bit 2, manual range (inverse of auto).
    FLAG_APO: flags2 bit 3, auto power-off.
    FLAG_BAR_NEGATIVE: flags3 bit 0, bar polarity.
    FLAG_PEAK_MIN: flags3 bit 1, P-MIN peak.
    FLAG_PEAK_MAX: flags3 bit 2, P-MAX peak.
    FLAG_AC: flags3 bit 3, AC component.

Functions:
    function_for_mode: The measurement function of a mode byte.
    unit_for_mode: The display unit of a mode byte.
    range_for_mode: One fixed range of a mode byte by its index.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from ...base.capabilities import MeasurementFunction, Range

MODE_FUNCTIONS: Final[Mapping[int, MeasurementFunction | None]] = {
    0x00: MeasurementFunction.ACV,
    0x01: MeasurementFunction.ACV,
    0x02: MeasurementFunction.DCV,
    0x03: MeasurementFunction.DCV,
    0x04: MeasurementFunction.FREQ,
    0x05: None,
    0x06: MeasurementFunction.RES2W,
    0x07: MeasurementFunction.CONT,
    0x08: MeasurementFunction.DIODE,
    0x09: MeasurementFunction.CAP,
    0x0C: MeasurementFunction.DCI,
    0x0D: MeasurementFunction.ACI,
    0x0E: MeasurementFunction.DCI,
    0x0F: MeasurementFunction.ACI,
    0x10: MeasurementFunction.DCI,
    0x11: MeasurementFunction.ACI,
    0x12: None,
    0x14: None,
    0x18: MeasurementFunction.ACV,
    0x19: MeasurementFunction.ACV,
}
"""The measurement function each mode byte maps to (spec §11)."""

MODE_UNITS: Final[Mapping[int, str]] = {
    0x00: "V",
    0x01: "mV",
    0x02: "V",
    0x03: "mV",
    0x04: "Hz",
    0x05: "%",
    0x06: "OHM",
    0x07: "OHM",
    0x08: "V",
    0x09: "F",
    0x0C: "µA",
    0x0D: "µA",
    0x0E: "mA",
    0x0F: "mA",
    0x10: "A",
    0x11: "A",
    0x12: "β",
    0x14: "level",
    0x18: "V",
    0x19: "V",
}
"""The unit carried by each mode byte; the display text never supplies it."""

RANGES_BY_MODE: Final[Mapping[int, tuple[Range, ...]]] = {
    0x00: (
        Range(index=0, full_scale=2.2, unit="V", label="2.2 V"),
        Range(index=1, full_scale=22.0, unit="V", label="22 V"),
        Range(index=2, full_scale=220.0, unit="V", label="220 V"),
        Range(index=3, full_scale=1000.0, unit="V", label="1000 V"),
    ),
    0x01: (Range(index=0, full_scale=0.22, unit="V", label="220 mV"),),
    0x02: (
        Range(index=0, full_scale=2.2, unit="V", label="2.2 V"),
        Range(index=1, full_scale=22.0, unit="V", label="22 V"),
        Range(index=2, full_scale=220.0, unit="V", label="220 V"),
        Range(index=3, full_scale=1000.0, unit="V", label="1000 V"),
    ),
    0x03: (Range(index=0, full_scale=0.22, unit="V", label="220 mV"),),
    0x04: (
        Range(index=0, full_scale=22.0, unit="HZ", label="22 Hz"),
        Range(index=1, full_scale=220.0, unit="HZ", label="220 Hz"),
        Range(index=2, full_scale=2200.0, unit="HZ", label="2.2 kHz"),
        Range(index=3, full_scale=22000.0, unit="HZ", label="22 kHz"),
        Range(index=4, full_scale=220000.0, unit="HZ", label="220 kHz"),
        Range(index=5, full_scale=2.2e6, unit="HZ", label="2.2 MHz"),
        Range(index=6, full_scale=22.0e6, unit="HZ", label="22 MHz"),
        Range(index=7, full_scale=220.0e6, unit="HZ", label="220 MHz"),
    ),
    0x05: (Range(index=0, full_scale=100.0, unit="%", label="100 %"),),
    0x06: (
        Range(index=0, full_scale=220.0, unit="OHM", label="220 Ω"),
        Range(index=1, full_scale=2200.0, unit="OHM", label="2.2 kΩ"),
        Range(index=2, full_scale=22000.0, unit="OHM", label="22 kΩ"),
        Range(index=3, full_scale=220000.0, unit="OHM", label="220 kΩ"),
        Range(index=4, full_scale=2.2e6, unit="OHM", label="2.2 MΩ"),
        Range(index=5, full_scale=22.0e6, unit="OHM", label="22 MΩ"),
        Range(index=6, full_scale=220.0e6, unit="OHM", label="220 MΩ"),
    ),
    0x07: (Range(index=0, full_scale=220.0, unit="OHM", label="220 Ω"),),
    0x08: (Range(index=0, full_scale=2.2, unit="V", label="2.2 V"),),
    0x09: (
        Range(index=0, full_scale=22.0e-9, unit="F", label="22 nF"),
        Range(index=1, full_scale=220.0e-9, unit="F", label="220 nF"),
        Range(index=2, full_scale=2.2e-6, unit="F", label="2.2 µF"),
        Range(index=3, full_scale=22.0e-6, unit="F", label="22 µF"),
        Range(index=4, full_scale=220.0e-6, unit="F", label="220 µF"),
        Range(index=5, full_scale=2.2e-3, unit="F", label="2.2 mF"),
        Range(index=6, full_scale=22.0e-3, unit="F", label="22 mF"),
        Range(index=7, full_scale=220.0e-3, unit="F", label="220 mF"),
    ),
    0x0C: (
        Range(index=0, full_scale=220.0e-6, unit="A", label="220 µA"),
        Range(index=1, full_scale=2200.0e-6, unit="A", label="2200 µA"),
    ),
    0x0D: (
        Range(index=0, full_scale=220.0e-6, unit="A", label="220 µA"),
        Range(index=1, full_scale=2200.0e-6, unit="A", label="2200 µA"),
    ),
    0x0E: (
        Range(index=0, full_scale=22.0e-3, unit="A", label="22 mA"),
        Range(index=1, full_scale=220.0e-3, unit="A", label="220 mA"),
    ),
    0x0F: (
        Range(index=0, full_scale=22.0e-3, unit="A", label="22 mA"),
        Range(index=1, full_scale=220.0e-3, unit="A", label="220 mA"),
    ),
    # The deck documents only the 20 A rung (index 1) for DC and AC current; it
    # gives no full scale for index 0. Omitting index 0 makes a reading there
    # resolve to no range instead of a guessed one.
    0x10: (Range(index=1, full_scale=20.0, unit="A", label="20 A"),),
    0x11: (Range(index=1, full_scale=20.0, unit="A", label="20 A"),),
    0x12: (Range(index=0, full_scale=1000.0, unit="β", label="1000 β"),),
    0x18: (
        Range(index=0, full_scale=2.2, unit="V", label="2.2 V"),
        Range(index=1, full_scale=22.0, unit="V", label="22 V"),
        Range(index=2, full_scale=220.0, unit="V", label="220 V"),
        Range(index=3, full_scale=1000.0, unit="V", label="1000 V"),
    ),
    0x19: (
        Range(index=0, full_scale=2.2, unit="V", label="2.2 V"),
        Range(index=1, full_scale=22.0, unit="V", label="22 V"),
        Range(index=2, full_scale=220.0, unit="V", label="220 V"),
        Range(index=3, full_scale=1000.0, unit="V", label="1000 V"),
    ),
}
"""Fixed ranges per mode byte; a mode absent here has no enumerated ranges."""

AUTO_RANGE_MODES: Final[frozenset[int]] = frozenset(
    {
        0x00,
        0x02,
        0x04,
        0x06,
        0x09,
        0x0C,
        0x0D,
        0x0E,
        0x0F,
        0x18,
        0x19,
    }
)
"""The mode bytes whose dialed function has auto-range. The mV, duty,
continuity, diode, hFE and NCV functions have a single fixed range, and NCV
none; the A position (``0x10``/``0x11``) has a single 20 A rung with no
auto-range, so it is manual-only (verified on hardware)."""

AUTO_ONLY_MODES: Final[frozenset[int]] = frozenset({0x04})
"""The mode bytes whose range is always automatic. The meter ignores ``0x46`` on
the frequency function — the physical RANGE key only beeps — so a manual rung
cannot be selected; ``0x04`` Hz is the only such UT161E mode."""

FLAG_REL: Final = 0x01
FLAG_HOLD: Final = 0x02
FLAG_MIN: Final = 0x04
FLAG_MAX: Final = 0x08
"""flags1: relative, hold, minimum and maximum tracking."""

FLAG_HIGH_VOLTAGE: Final = 0x01
FLAG_LOW_BATTERY: Final = 0x02
FLAG_MANUAL: Final = 0x04
FLAG_APO: Final = 0x08
"""flags2: high-voltage warning, low battery, manual range, auto power-off."""

FLAG_BAR_NEGATIVE: Final = 0x01
FLAG_PEAK_MIN: Final = 0x02
FLAG_PEAK_MAX: Final = 0x04
FLAG_AC: Final = 0x08
"""flags3: bar polarity, P-MIN, P-MAX, AC component."""


def function_for_mode(mode: int) -> MeasurementFunction | None:
    """
    Return the measurement function of a mode byte.

    Args:
        mode: The raw mode byte of a measurement frame.

    Returns:
        MeasurementFunction | None: The mapped function, or ``None`` when the
        mode has no enum member or is unknown to this table.
    """
    return MODE_FUNCTIONS.get(mode)


def unit_for_mode(mode: int) -> str | None:
    """
    Return the display unit of a mode byte.

    Args:
        mode: The raw mode byte of a measurement frame.

    Returns:
        str | None: The unit, or ``None`` when the mode byte is unknown.
    """
    return MODE_UNITS.get(mode)


def range_for_mode(mode: int, index: int) -> Range | None:
    """
    Look up one fixed range of a mode byte.

    Args:
        mode: The raw mode byte of a measurement frame.
        index: The range index, already masked out of the wire byte.

    Returns:
        Range | None: The matching range, or ``None`` when the mode has no
        table or the table holds no range with that index.
    """
    return next(
        (item for item in RANGES_BY_MODE.get(mode, ()) if item.index == index),
        None,
    )
