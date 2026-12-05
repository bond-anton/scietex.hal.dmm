"""Tests for the DM3000 range tables."""

import pytest

try:
    from src.scietex.hal.dmm.base import MeasurementFunction, Range
    from src.scietex.hal.dmm.rigol.dm3000.ranges import (
        OVERLOAD_THRESHOLD,
        RANGES,
        measurable_functions,
        range_for_index,
        ranges_for,
        unit_for,
    )
except ImportError:
    from scietex.hal.dmm.base import MeasurementFunction, Range
    from scietex.hal.dmm.rigol.dm3000.ranges import (
        OVERLOAD_THRESHOLD,
        RANGES,
        measurable_functions,
        range_for_index,
        ranges_for,
        unit_for,
    )

RANGED_FUNCTIONS = list(RANGES)
ALL_FUNCTIONS = list(MeasurementFunction)
UNITS = {"V", "A", "OHM", "F", "HZ", "S"}


def test_every_function_has_a_unit() -> None:
    """Every selectable function reports the unit it measures in."""
    assert {function: unit_for(function) for function in ALL_FUNCTIONS} == {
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


def test_measurable_functions_covers_the_enum() -> None:
    """The family can select every function the capability enum knows."""
    assert measurable_functions == tuple(MeasurementFunction)


@pytest.mark.parametrize("function", RANGED_FUNCTIONS)
def test_indices_are_contiguous_from_zero(function) -> None:
    """The device numbering runs 0..n-1 in table order."""
    assert [item.index for item in RANGES[function]] == list(
        range(len(RANGES[function]))
    )


@pytest.mark.parametrize("function", RANGED_FUNCTIONS)
def test_indices_are_unique(function) -> None:
    """No index appears twice within one table."""
    indices = [item.index for item in RANGES[function]]
    assert len(indices) == len(set(indices))


@pytest.mark.parametrize("function", RANGED_FUNCTIONS)
def test_unit_is_consistent_within_a_table(function) -> None:
    """A table never mixes units."""
    assert {item.unit for item in RANGES[function]} == {unit_for(function)}


@pytest.mark.parametrize("function", RANGED_FUNCTIONS)
def test_units_are_known(function) -> None:
    """Every range unit is one of the documented symbols."""
    assert {item.unit for item in RANGES[function]} <= UNITS


@pytest.mark.parametrize("function", RANGED_FUNCTIONS)
def test_full_scales_increase(function) -> None:
    """Ranges are ordered from the finest to the widest."""
    scales = [item.full_scale for item in RANGES[function]]
    assert scales == sorted(scales)
    assert all(scale > 0 for scale in scales)


@pytest.mark.parametrize("function", RANGED_FUNCTIONS)
def test_labels_are_present(function) -> None:
    """Every range carries a human-readable label."""
    assert all(item.label for item in RANGES[function])


@pytest.mark.parametrize(
    ("function", "count"),
    [
        (MeasurementFunction.DCV, 5),
        (MeasurementFunction.ACV, 5),
        (MeasurementFunction.DCI, 6),
        (MeasurementFunction.ACI, 4),
        (MeasurementFunction.RES2W, 7),
        (MeasurementFunction.RES4W, 7),
        (MeasurementFunction.CAP, 6),
        (MeasurementFunction.FREQ, 5),
        (MeasurementFunction.PERIOD, 5),
    ],
)
def test_range_counts(function, count) -> None:
    """The number of ranges matches the manual."""
    assert len(RANGES[function]) == count


@pytest.mark.parametrize(
    ("function", "index", "full_scale", "unit"),
    [
        (MeasurementFunction.DCV, 4, 1000.0, "V"),
        (MeasurementFunction.ACV, 4, 750.0, "V"),
        (MeasurementFunction.DCI, 0, 200e-6, "A"),
        (MeasurementFunction.DCI, 5, 10.0, "A"),
        (MeasurementFunction.ACI, 0, 20e-3, "A"),
        (MeasurementFunction.ACI, 3, 10.0, "A"),
        (MeasurementFunction.RES2W, 6, 100e6, "OHM"),
        (MeasurementFunction.RES4W, 6, 100e6, "OHM"),
        (MeasurementFunction.CAP, 0, 2e-9, "F"),
        (MeasurementFunction.CAP, 5, 10e-3, "F"),
        (MeasurementFunction.FREQ, 4, 750.0, "HZ"),
        (MeasurementFunction.PERIOD, 0, 0.2, "S"),
    ],
)
def test_spot_full_scales(function, index, full_scale, unit) -> None:
    """The verified full scales appear at their device index."""
    item = range_for_index(function, index)

    assert isinstance(item, Range)
    assert item.full_scale == pytest.approx(full_scale)
    assert item.unit == unit


def test_range_for_index_rejects_an_out_of_table_index() -> None:
    """ACI has four ranges; index four is not one of them."""
    assert range_for_index(MeasurementFunction.ACI, 4) is None
    assert range_for_index(MeasurementFunction.DCV, 7) is None


def test_functions_without_ranges() -> None:
    """Continuity and diode accept no range parameter."""
    assert ranges_for(MeasurementFunction.CONT) == ()
    assert ranges_for(MeasurementFunction.DIODE) == ()
    assert range_for_index(MeasurementFunction.CONT, 0) is None


def test_ranges_for_returns_the_table() -> None:
    """A ranged function returns its full table."""
    assert ranges_for(MeasurementFunction.DCV) is RANGES[MeasurementFunction.DCV]


def test_overload_threshold() -> None:
    """The device reports an overload at 9.0e15, not at the SCPI infinity."""
    assert OVERLOAD_THRESHOLD == 9.0e15
