"""Fixed measurement ranges of the UNI-T UT8806E.

The device numbers the ranges of each function from zero and the numbering is
contiguous. The tables below reproduce the full scales from the programming
manual.

Frequency and period have no front end of their own: the device couples their
range index to the ACV input range, so their five entries carry the ACV full
scale while :attr:`~scietex.hal.dmm.base.capabilities.Range.unit` names the
measured quantity. The range index is still the ACV gate a caller selects.

Continuity and diode accept no range parameter and therefore have no table.
They are selectable functions all the same, which is why
:data:`measurable_functions` lists them.

Constants:
    OVERLOAD_THRESHOLD: The magnitude the device reports as an overload.
    RANGES: The range table of every ranged measurement function.
    measurable_functions: The functions the family can select.

Functions:
    ranges_for: The range table of one function.
    range_for_index: One range of a function by its device index.
    range_for_full_scale: One range of a function by its full-scale value.
    unit_for: The unit a function measures in.
"""

from __future__ import annotations

import math
from typing import Final

from ...base.capabilities import MeasurementFunction, Range

OVERLOAD_THRESHOLD: Final = 9.9e37
"""Response magnitude at or above which the device reports an overload."""

measurable_functions: Final[tuple[MeasurementFunction, ...]] = tuple(
    MeasurementFunction
)
"""Every measurement function the UT8806E can select."""

_UNIT_BY_FUNCTION: Final[dict[MeasurementFunction, str]] = {
    MeasurementFunction.DCV: "V",
    MeasurementFunction.ACV: "V",
    MeasurementFunction.DCI: "A",
    MeasurementFunction.ACI: "A",
    MeasurementFunction.RES2W: "OHM",
    MeasurementFunction.RES4W: "OHM",
    MeasurementFunction.FREQ: "HZ",
    MeasurementFunction.PERIOD: "S",
    MeasurementFunction.CAP: "F",
    MeasurementFunction.CONT: "OHM",
    MeasurementFunction.DIODE: "V",
}

RANGES: Final[dict[MeasurementFunction, tuple[Range, ...]]] = {
    MeasurementFunction.DCV: (
        Range(index=0, full_scale=0.2, unit="V", label="200 mV"),
        Range(index=1, full_scale=2.0, unit="V", label="2 V"),
        Range(index=2, full_scale=20.0, unit="V", label="20 V"),
        Range(index=3, full_scale=200.0, unit="V", label="200 V"),
        Range(index=4, full_scale=1000.0, unit="V", label="1000 V"),
    ),
    MeasurementFunction.ACV: (
        Range(index=0, full_scale=0.2, unit="V", label="200 mV"),
        Range(index=1, full_scale=2.0, unit="V", label="2 V"),
        Range(index=2, full_scale=20.0, unit="V", label="20 V"),
        Range(index=3, full_scale=200.0, unit="V", label="200 V"),
        Range(index=4, full_scale=750.0, unit="V", label="750 V"),
    ),
    MeasurementFunction.DCI: (
        Range(index=0, full_scale=200e-6, unit="A", label="200 µA"),
        Range(index=1, full_scale=2e-3, unit="A", label="2 mA"),
        Range(index=2, full_scale=20e-3, unit="A", label="20 mA"),
        Range(index=3, full_scale=200e-3, unit="A", label="200 mA"),
        Range(index=4, full_scale=2.0, unit="A", label="2 A"),
        Range(index=5, full_scale=10.0, unit="A", label="10 A"),
    ),
    MeasurementFunction.ACI: (
        Range(index=0, full_scale=20e-3, unit="A", label="20 mA"),
        Range(index=1, full_scale=200e-3, unit="A", label="200 mA"),
        Range(index=2, full_scale=2.0, unit="A", label="2 A"),
        Range(index=3, full_scale=10.0, unit="A", label="10 A"),
    ),
    MeasurementFunction.RES2W: (
        Range(index=0, full_scale=200.0, unit="OHM", label="200 Ω"),
        Range(index=1, full_scale=2e3, unit="OHM", label="2 kΩ"),
        Range(index=2, full_scale=20e3, unit="OHM", label="20 kΩ"),
        Range(index=3, full_scale=200e3, unit="OHM", label="200 kΩ"),
        Range(index=4, full_scale=2e6, unit="OHM", label="2 MΩ"),
        Range(index=5, full_scale=10e6, unit="OHM", label="10 MΩ"),
        Range(index=6, full_scale=100e6, unit="OHM", label="100 MΩ"),
        Range(index=7, full_scale=1e9, unit="OHM", label="1 GΩ"),
    ),
    MeasurementFunction.RES4W: (
        Range(index=0, full_scale=200.0, unit="OHM", label="200 Ω"),
        Range(index=1, full_scale=2e3, unit="OHM", label="2 kΩ"),
        Range(index=2, full_scale=20e3, unit="OHM", label="20 kΩ"),
        Range(index=3, full_scale=200e3, unit="OHM", label="200 kΩ"),
        Range(index=4, full_scale=2e6, unit="OHM", label="2 MΩ"),
    ),
    MeasurementFunction.CAP: (
        Range(index=0, full_scale=2e-9, unit="F", label="2 nF"),
        Range(index=1, full_scale=20e-9, unit="F", label="20 nF"),
        Range(index=2, full_scale=200e-9, unit="F", label="200 nF"),
        Range(index=3, full_scale=2e-6, unit="F", label="2 µF"),
        Range(index=4, full_scale=20e-6, unit="F", label="20 µF"),
        Range(index=5, full_scale=200e-6, unit="F", label="200 µF"),
        Range(index=6, full_scale=2e-3, unit="F", label="2 mF"),
        Range(index=7, full_scale=100e-3, unit="F", label="100 mF"),
    ),
    MeasurementFunction.FREQ: (
        Range(index=0, full_scale=0.2, unit="HZ", label="200 mV"),
        Range(index=1, full_scale=2.0, unit="HZ", label="2 V"),
        Range(index=2, full_scale=20.0, unit="HZ", label="20 V"),
        Range(index=3, full_scale=200.0, unit="HZ", label="200 V"),
        Range(index=4, full_scale=750.0, unit="HZ", label="750 V"),
    ),
    MeasurementFunction.PERIOD: (
        Range(index=0, full_scale=0.2, unit="S", label="200 mV"),
        Range(index=1, full_scale=2.0, unit="S", label="2 V"),
        Range(index=2, full_scale=20.0, unit="S", label="20 V"),
        Range(index=3, full_scale=200.0, unit="S", label="200 V"),
        Range(index=4, full_scale=750.0, unit="S", label="750 V"),
    ),
}
"""Full scale and unit of every fixed range, per measurement function."""


def ranges_for(function: MeasurementFunction) -> tuple[Range, ...]:
    """
    Return the fixed ranges of a function.

    Args:
        function: The measurement function to look up.

    Returns:
        tuple[Range, ...]: The range table, or ``()`` when the function accepts
        no range parameter.
    """
    return RANGES.get(function, ())


def range_for_index(function: MeasurementFunction, index: int) -> Range | None:
    """
    Look up one range of a function by its device index.

    Args:
        function: The measurement function to look up.
        index: The device range index to find.

    Returns:
        Range | None: The matching range, or ``None`` when the function has no
        table or the table holds no range with that index.
    """
    return next((item for item in ranges_for(function) if item.index == index), None)


def range_for_full_scale(
    function: MeasurementFunction, full_scale: float, *, rel_tol: float = 1e-6
) -> Range | None:
    """
    Look up one range of a function by its full-scale value.

    The device reports the selected range as a full-scale value rather than an
    index, so the driver maps the answer back to the table entry it belongs to.

    Args:
        function: The measurement function to look up.
        full_scale: The full-scale value the device reported.
        rel_tol: Relative tolerance for the comparison, to absorb the device's
            rounding of the reported value.

    Returns:
        Range | None: The matching range, or ``None`` when the function has no
        table or no entry matches within ``rel_tol``.
    """
    return next(
        (
            item
            for item in ranges_for(function)
            if math.isclose(item.full_scale, full_scale, rel_tol=rel_tol)
        ),
        None,
    )


def unit_for(function: MeasurementFunction) -> str:
    """
    Return the unit a function measures in.

    Args:
        function: The measurement function to look up.

    Returns:
        str: ``"V"``, ``"A"``, ``"OHM"``, ``"F"``, ``"HZ"`` or ``"S"``.
    """
    return _UNIT_BY_FUNCTION[function]
