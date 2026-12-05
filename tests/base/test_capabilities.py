"""Tests for the capability model."""

from dataclasses import FrozenInstanceError, fields
from typing import get_type_hints

import pytest

try:
    from src.scietex.hal.dmm.base.capabilities import (
        RATE_READINGS_PER_SECOND,
        Access,
        CommandSet,
        DmmCapabilities,
        DmmSpecifications,
        FunctionCapabilities,
        InputImpedance,
        InputImpedanceCapabilities,
        MeasurementFunction,
        Range,
        RangeSelector,
        Rate,
    )
except ImportError:
    from scietex.hal.dmm.base.capabilities import (
        RATE_READINGS_PER_SECOND,
        Access,
        CommandSet,
        DmmCapabilities,
        DmmSpecifications,
        FunctionCapabilities,
        InputImpedance,
        InputImpedanceCapabilities,
        MeasurementFunction,
        Range,
        RangeSelector,
        Rate,
    )

LOW_VOLTAGE_RANGE = Range(index=0, full_scale=0.2, unit="V", label="200 mV")
HIGH_VOLTAGE_RANGE = Range(index=4, full_scale=1000.0, unit="V", label="1000 V")


def test_defaults_advertise_nothing() -> None:
    """Every capability group defaults to unsupported with no options."""
    capabilities = DmmCapabilities()

    assert capabilities.measurement.functions == ()
    assert capabilities.measurement.ranges == {}
    assert capabilities.measurement.rate == Access(read=False, write=False)
    assert capabilities.measurement.auto_range == Access(read=False, write=False)
    assert capabilities.input_impedance.access == Access(read=False, write=False)
    assert capabilities.input_impedance.options == ()
    assert capabilities.identity == Access(read=False, write=False)
    assert capabilities.error_queue == Access(read=False, write=False)
    assert capabilities.command_set == Access(read=False, write=False)


def test_default_specifications_carry_the_bench_meter_limits() -> None:
    """The static defaults are the 5.5-digit, 1000 V, 10 A envelope."""
    specifications = DmmSpecifications()

    assert specifications.digits == 5.5
    assert specifications.max_dcv_v == 1000.0
    assert specifications.max_acv_v == 750.0
    assert specifications.max_current_a == 10.0
    assert specifications.max_resistance_ohm == 100.0e6
    assert specifications.best_dcv_resolution_v is None
    assert specifications.continuity_max_ohm is None
    assert specifications.diode_max_v is None


@pytest.mark.parametrize(
    ("access", "expected"),
    [
        (Access(read=False, write=False), False),
        (Access(read=True, write=False), True),
        (Access(read=False, write=True), True),
        (Access(read=True, write=True), True),
    ],
)
def test_access_bool_reflects_either_direction(access, expected) -> None:
    """An access is truthy when at least one direction is available."""
    assert bool(access) is expected


def test_missing_range_table_returns_empty_tuple_and_none() -> None:
    """A function without a table answers empty rather than raising."""
    capabilities = DmmCapabilities()

    assert capabilities.measurement.supports(MeasurementFunction.DCV) is False
    assert capabilities.measurement.ranges_for(MeasurementFunction.DCV) == ()
    assert capabilities.measurement.range_for_index(MeasurementFunction.DCV, 0) is None


def test_range_table_answers_per_function() -> None:
    """A table is scoped to its function; other functions stay empty."""
    measurement = FunctionCapabilities(
        functions=(MeasurementFunction.DCV, MeasurementFunction.RES2W),
        ranges={
            MeasurementFunction.DCV: (LOW_VOLTAGE_RANGE, HIGH_VOLTAGE_RANGE),
        },
    )
    capabilities = DmmCapabilities(measurement=measurement)

    assert capabilities.measurement.supports(MeasurementFunction.DCV) is True
    assert capabilities.measurement.supports(MeasurementFunction.RES2W) is True
    assert capabilities.measurement.supports(MeasurementFunction.ACV) is False
    assert capabilities.measurement.ranges_for(MeasurementFunction.DCV) == (
        LOW_VOLTAGE_RANGE,
        HIGH_VOLTAGE_RANGE,
    )
    assert capabilities.measurement.ranges_for(MeasurementFunction.RES2W) == ()


def test_range_for_index_uses_the_device_index() -> None:
    """Lookup follows ``Range.index``, not the tuple position."""
    measurement = FunctionCapabilities(
        functions=(MeasurementFunction.DCV,),
        ranges={MeasurementFunction.DCV: (HIGH_VOLTAGE_RANGE, LOW_VOLTAGE_RANGE)},
    )

    assert (
        measurement.range_for_index(MeasurementFunction.DCV, LOW_VOLTAGE_RANGE.index)
        == LOW_VOLTAGE_RANGE
    )
    assert measurement.range_for_index(MeasurementFunction.DCV, 99) is None


def test_range_equality_compares_every_field() -> None:
    """Two ranges are equal only when index, scale, unit and label match."""
    same = Range(index=0, full_scale=0.2, unit="V", label="200 mV")
    other_label = Range(index=0, full_scale=0.2, unit="V", label="200mV")

    assert same == LOW_VOLTAGE_RANGE
    assert other_label != LOW_VOLTAGE_RANGE
    assert HIGH_VOLTAGE_RANGE != LOW_VOLTAGE_RANGE


def test_input_impedance_group_bool_tracks_access() -> None:
    """The impedance group is supported only when its switch is."""
    assert bool(InputImpedanceCapabilities()) is False
    assert (
        bool(
            InputImpedanceCapabilities(
                access=Access(read=True),
                options=(InputImpedance.MEG10,),
            )
        )
        is True
    )


@pytest.mark.parametrize(
    "instance",
    [
        LOW_VOLTAGE_RANGE,
        Access(read=True, write=True),
        FunctionCapabilities(functions=(MeasurementFunction.DCV,)),
        InputImpedanceCapabilities(access=Access(read=True)),
        DmmSpecifications(),
        DmmCapabilities(),
    ],
    ids=["range", "access", "functions", "impedance", "specifications", "dmm"],
)
def test_capability_dataclasses_are_frozen(instance) -> None:
    """A capability value is immutable once constructed."""
    field_name = fields(instance)[0].name

    with pytest.raises(FrozenInstanceError):
        setattr(instance, field_name, None)


@pytest.mark.parametrize(
    ("member", "expected"),
    [
        (MeasurementFunction.DCV, "VOLT:DC"),
        (MeasurementFunction.ACV, "VOLT:AC"),
        (MeasurementFunction.DCI, "CURR:DC"),
        (MeasurementFunction.ACI, "CURR:AC"),
        (MeasurementFunction.RES2W, "RES"),
        (MeasurementFunction.RES4W, "FRES"),
        (MeasurementFunction.FREQ, "FREQ"),
        (MeasurementFunction.PERIOD, "PER"),
        (MeasurementFunction.CAP, "CAP"),
        (MeasurementFunction.CONT, "CONT"),
        (MeasurementFunction.DIODE, "DIODe"),
    ],
)
def test_measurement_function_member_is_the_wire_spelling(member, expected) -> None:
    """Each function carries its SCPI spelling as the member value."""
    assert member == expected
    assert isinstance(member, str)


def test_measurement_function_covers_every_declared_member() -> None:
    """The enum holds exactly the eleven documented functions."""
    assert [member.name for member in MeasurementFunction] == [
        "DCV",
        "ACV",
        "DCI",
        "ACI",
        "RES2W",
        "RES4W",
        "FREQ",
        "PERIOD",
        "CAP",
        "CONT",
        "DIODE",
    ]


def test_rate_reading_table_matches_the_three_rates() -> None:
    """Every rate has one readings-per-second entry and no value is zero."""
    assert set(RATE_READINGS_PER_SECOND) == set(Rate)
    assert RATE_READINGS_PER_SECOND[Rate.FAST] == 123.0
    assert RATE_READINGS_PER_SECOND[Rate.MEDIUM] == 20.0
    assert RATE_READINGS_PER_SECOND[Rate.SLOW] == 2.5
    assert all(value > 0 for value in RATE_READINGS_PER_SECOND.values())


def test_rate_member_is_the_wire_spelling() -> None:
    """The rate value is the single-letter SCPI spelling."""
    assert [member.value for member in Rate] == ["F", "M", "S"]


def test_range_selector_member_is_the_wire_spelling() -> None:
    """The selector sentinels are the SCPI mnemonics."""
    assert [member.value for member in RangeSelector] == ["MIN", "MAX", "DEF"]


def test_command_set_member_is_the_dialect_name() -> None:
    """The dialect enum names the three supported SCPI families."""
    assert [member.value for member in CommandSet] == ["RIGOL", "AGILENT", "FLUKE"]


def test_input_impedance_member_is_the_wire_spelling() -> None:
    """The impedance values are the SCPI spellings of megohm and gigohm."""
    assert [member.value for member in InputImpedance] == ["10M", "10G"]


def test_range_unit_is_a_plain_string() -> None:
    """The unit stays a string so the model does not invent a unit enum."""
    assert get_type_hints(Range)["unit"] is str
    assert LOW_VOLTAGE_RANGE.unit == "V"
