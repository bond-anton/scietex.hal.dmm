"""Tests for the UT8806E range tables."""

import pytest

try:
    from src.scietex.hal.dmm.base import MeasurementFunction
    from src.scietex.hal.dmm.unit.ut8806 import (
        OVERLOAD_THRESHOLD,
        RANGES,
        measurable_functions,
        range_for_full_scale,
        range_for_index,
        ranges_for,
        unit_for,
    )
except ImportError:
    from scietex.hal.dmm.base import MeasurementFunction
    from scietex.hal.dmm.unit.ut8806 import (
        OVERLOAD_THRESHOLD,
        RANGES,
        measurable_functions,
        range_for_full_scale,
        range_for_index,
        ranges_for,
        unit_for,
    )


def test_overload_threshold() -> None:
    """The overload magnitude is the device's 9.9e37 sentinel."""
    assert OVERLOAD_THRESHOLD == 9.9e37


def test_measurable_functions_cover_every_member() -> None:
    """Every measurement function the enum defines is selectable."""
    assert measurable_functions == tuple(MeasurementFunction)


@pytest.mark.parametrize(
    ("function", "count"),
    [
        (MeasurementFunction.DCV, 5),
        (MeasurementFunction.ACV, 5),
        (MeasurementFunction.DCI, 6),
        (MeasurementFunction.ACI, 4),
        (MeasurementFunction.RES2W, 8),
        (MeasurementFunction.RES4W, 5),
        (MeasurementFunction.CAP, 8),
        (MeasurementFunction.FREQ, 5),
        (MeasurementFunction.PERIOD, 5),
    ],
)
def test_range_table_counts(function: MeasurementFunction, count: int) -> None:
    """Each ranged function has the documented number of ranges."""
    assert len(ranges_for(function)) == count


def test_range_indices_are_contiguous() -> None:
    """Every table numbers its ranges from zero without gaps."""
    for table in RANGES.values():
        assert [item.index for item in table] == list(range(len(table)))


def test_continuity_and_diode_have_no_range_table() -> None:
    """Continuity and diode accept no range parameter."""
    assert ranges_for(MeasurementFunction.CONT) == ()
    assert ranges_for(MeasurementFunction.DIODE) == ()


def test_range_for_index() -> None:
    """A range is looked up by its device index."""
    entry = range_for_index(MeasurementFunction.DCV, 2)
    assert entry is not None
    assert entry.full_scale == 20.0
    assert range_for_index(MeasurementFunction.DCV, 99) is None


def test_range_for_full_scale_exact() -> None:
    """A reported full scale maps back to its table entry."""
    entry = range_for_full_scale(MeasurementFunction.DCV, 20.0)
    assert entry is not None
    assert entry.index == 2


def test_range_for_full_scale_absorbs_rounding() -> None:
    """The device's rounded full scale still matches its entry."""
    entry = range_for_full_scale(MeasurementFunction.RES2W, 100e6)
    assert entry is not None
    assert entry.index == 6
    entry = range_for_full_scale(MeasurementFunction.CAP, 2e-6)
    assert entry is not None
    assert entry.index == 3


def test_range_for_full_scale_rejects_unknown() -> None:
    """A full scale that matches no entry is not mapped."""
    assert range_for_full_scale(MeasurementFunction.DCV, 123.0) is None


def test_unit_for() -> None:
    """Each function reports its measurement unit."""
    assert unit_for(MeasurementFunction.DCV) == "V"
    assert unit_for(MeasurementFunction.DCI) == "A"
    assert unit_for(MeasurementFunction.RES2W) == "OHM"
    assert unit_for(MeasurementFunction.FREQ) == "HZ"
    assert unit_for(MeasurementFunction.PERIOD) == "S"
    assert unit_for(MeasurementFunction.CAP) == "F"
