"""Tests for the UNI-T UT161E mode, unit, flag and range tables."""

import pytest

try:
    from src.scietex.hal.dmm.base import MeasurementFunction, Range
    from src.scietex.hal.dmm.unit.ut161.codes import (
        FLAG_AC,
        FLAG_APO,
        FLAG_BAR_NEGATIVE,
        FLAG_HIGH_VOLTAGE,
        FLAG_HOLD,
        FLAG_LOW_BATTERY,
        FLAG_MANUAL,
        FLAG_MAX,
        FLAG_MIN,
        FLAG_PEAK_MAX,
        FLAG_PEAK_MIN,
        FLAG_REL,
        MODE_FUNCTIONS,
        MODE_UNITS,
        RANGES_BY_MODE,
        function_for_mode,
        range_for_mode,
        unit_for_mode,
    )
except ImportError:
    from scietex.hal.dmm.base import MeasurementFunction, Range
    from scietex.hal.dmm.unit.ut161.codes import (
        FLAG_AC,
        FLAG_APO,
        FLAG_BAR_NEGATIVE,
        FLAG_HIGH_VOLTAGE,
        FLAG_HOLD,
        FLAG_LOW_BATTERY,
        FLAG_MANUAL,
        FLAG_MAX,
        FLAG_MIN,
        FLAG_PEAK_MAX,
        FLAG_PEAK_MIN,
        FLAG_REL,
        MODE_FUNCTIONS,
        MODE_UNITS,
        RANGES_BY_MODE,
        function_for_mode,
        range_for_mode,
        unit_for_mode,
    )

MODE_FUNCTION_MAP = {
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

MODE_UNIT_MAP = {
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


def test_every_documented_mode_byte_has_a_function() -> None:
    """The function table covers every mode in spec §7, including the None ones."""
    assert dict(MODE_FUNCTIONS) == MODE_FUNCTION_MAP


def test_every_documented_mode_byte_has_a_unit() -> None:
    """The unit table covers every mode in spec §7, distinguishing the sub-units."""
    assert dict(MODE_UNITS) == MODE_UNIT_MAP


def test_function_and_unit_tables_share_their_keys() -> None:
    """No mode has a function without a unit, or the reverse."""
    assert set(MODE_FUNCTIONS) == set(MODE_UNITS)


def test_unknown_mode_resolves_to_none() -> None:
    """A firmware mode byte the tables do not know must not raise."""
    for helper in (function_for_mode, unit_for_mode):
        assert helper(0x7F) is None
    assert range_for_mode(0x7F, 0) is None
    assert range_for_mode(0x02, 99) is None


def test_function_and_unit_lookups() -> None:
    """The helper functions read the same tables."""
    assert function_for_mode(0x02) is MeasurementFunction.DCV
    assert function_for_mode(0x05) is None
    assert unit_for_mode(0x0C) == "µA"
    assert unit_for_mode(0x0E) == "mA"
    assert unit_for_mode(0x10) == "A"


def test_flag_constants() -> None:
    """Each flag constant names its bit position within its byte."""
    assert (FLAG_REL, FLAG_HOLD, FLAG_MIN, FLAG_MAX) == (0x01, 0x02, 0x04, 0x08)
    assert (FLAG_HIGH_VOLTAGE, FLAG_LOW_BATTERY, FLAG_MANUAL, FLAG_APO) == (
        0x01,
        0x02,
        0x04,
        0x08,
    )
    assert (FLAG_BAR_NEGATIVE, FLAG_PEAK_MIN, FLAG_PEAK_MAX, FLAG_AC) == (
        0x01,
        0x02,
        0x04,
        0x08,
    )


def test_ranged_modes_are_the_documented_ones() -> None:
    """Every mode with a range table, and no mode without one, is present."""
    assert set(RANGES_BY_MODE) == {
        0x00,
        0x01,
        0x02,
        0x03,
        0x04,
        0x05,
        0x06,
        0x07,
        0x08,
        0x09,
        0x0C,
        0x0D,
        0x0E,
        0x0F,
        0x10,
        0x11,
        0x12,
        0x18,
        0x19,
    }
    assert 0x14 not in RANGES_BY_MODE


def test_dca_aca_index_zero_is_omitted() -> None:
    """The deck gives no full scale for DC/AC current index zero."""
    for mode in (0x10, 0x11):
        assert range_for_mode(mode, 0) is None
        assert RANGES_BY_MODE[mode] == (
            Range(index=1, full_scale=20.0, unit="A", label="20 A"),
        )


@pytest.mark.parametrize("mode", list(RANGES_BY_MODE))
def test_range_indices_are_unique_and_ascending(mode) -> None:
    """Every table holds distinct indices and strictly increasing full scales."""
    table = RANGES_BY_MODE[mode]
    indices = [item.index for item in table]
    full_scales = [item.full_scale for item in table]
    assert len(indices) == len(set(indices))
    assert full_scales == sorted(full_scales)
    assert len(full_scales) == len(set(full_scales))


@pytest.mark.parametrize("mode", list(RANGES_BY_MODE))
def test_range_index_matches_position_when_zero_based(mode) -> None:
    """A table that starts at zero is numbered by position."""
    table = RANGES_BY_MODE[mode]
    if table[0].index == 0:
        assert [item.index for item in table] == list(range(len(table)))


def test_representative_full_scales() -> None:
    """Spot checks that the tables reproduce the spec's full scales."""
    assert range_for_mode(0x02, 3).full_scale == 1000.0
    assert range_for_mode(0x03, 0).full_scale == pytest.approx(0.22)
    assert range_for_mode(0x06, 6).full_scale == pytest.approx(220.0e6)
    assert range_for_mode(0x09, 7).full_scale == pytest.approx(220.0e-3)
    assert range_for_mode(0x04, 7).full_scale == pytest.approx(220.0e6)
    assert range_for_mode(0x0C, 1).full_scale == pytest.approx(2200.0e-6)
