"""Tests for the meter identity, state and reading snapshots."""

import msgspec
import pytest

try:
    from src.scietex.hal.dmm.base.capabilities import (
        CommandSet,
        InputImpedance,
        MeasurementFunction,
        Rate,
    )
    from src.scietex.hal.dmm.base.data import DmmState, Identity, Reading
except ImportError:
    from scietex.hal.dmm.base.capabilities import (
        CommandSet,
        InputImpedance,
        MeasurementFunction,
        Rate,
    )
    from scietex.hal.dmm.base.data import DmmState, Identity, Reading

_STATE_FIELDS = [
    "function",
    "range_index",
    "auto_range",
    "rate",
    "input_impedance",
    "command_set",
    "trigger_source",
]


def test_default_state_reports_nothing() -> None:
    """Every mutable-looking field defaults to ``None``, never zero or false."""
    state = DmmState()

    assert {field.name for field in msgspec.structs.fields(DmmState)} == set(
        _STATE_FIELDS
    )
    for name in _STATE_FIELDS:
        assert getattr(state, name) is None


def test_state_field_order_is_stable() -> None:
    """Declared order is the serialised order, so appends do not shuffle fields."""
    field_names = [field.name for field in msgspec.structs.fields(DmmState)]

    assert field_names == _STATE_FIELDS


def test_none_is_not_zero_or_false() -> None:
    """An unreported value stays unset; a reported zero or off stays itself."""
    assert DmmState().range_index is None
    assert DmmState().auto_range is None

    reported = DmmState(range_index=0, auto_range=False)

    assert reported.range_index == 0
    assert reported.range_index is not None
    assert reported.auto_range is False
    assert reported.auto_range is not None


def test_state_round_trips_every_enum_field() -> None:
    """Every enum-typed field keeps its member and serialises as its value."""
    state = DmmState(
        function=MeasurementFunction.RES4W,
        range_index=3,
        auto_range=False,
        rate=Rate.SLOW,
        input_impedance=InputImpedance.GIG10,
        command_set=CommandSet.RIGOL,
        trigger_source="IMM",
    )

    assert msgspec.to_builtins(state) == {
        "function": "FRES",
        "range_index": 3,
        "auto_range": False,
        "rate": "S",
        "input_impedance": "10G",
        "command_set": "RIGOL",
        "trigger_source": "IMM",
    }


def test_state_is_frozen() -> None:
    """A snapshot cannot be mutated in place."""
    state = DmmState()

    # msgspec frozen structs raise AttributeError, not FrozenInstanceError.
    with pytest.raises(AttributeError, match="immutable type"):
        state.auto_range = True


def test_unknown_state_keyword_is_rejected() -> None:
    """A misspelt field fails at construction instead of being ignored."""
    with pytest.raises(TypeError):
        DmmState(auto_rangee=True)


def test_identity_requires_the_four_identity_strings() -> None:
    """A partial identity is not a valid snapshot."""
    with pytest.raises(TypeError):
        Identity(vendor="RIGOL", model="DM3058E")

    identity = Identity(
        vendor="RIGOL",
        model="DM3058E",
        serial="DM3E000000001",
        firmware="00.01.13",
    )

    assert identity.vendor == "RIGOL"
    assert identity.model == "DM3058E"
    assert identity.serial == "DM3E000000001"
    assert identity.firmware == "00.01.13"
    assert identity.raw == ""


def test_identity_keeps_the_raw_response_when_given() -> None:
    """The driver can preserve the exact identity response."""
    identity = Identity(
        vendor="RIGOL",
        model="DM3058E",
        serial="SN",
        firmware="FW",
        raw="RIGOL,DIGITAL,DIGITAL,0,0.01.13",
    )

    assert msgspec.to_builtins(identity)["raw"] == "RIGOL,DIGITAL,DIGITAL,0,0.01.13"


def test_identity_is_frozen() -> None:
    """An identity snapshot cannot be mutated in place."""
    identity = Identity(vendor="v", model="m", serial="s", firmware="f")

    with pytest.raises(AttributeError, match="immutable type"):
        identity.serial = "other"


def test_default_reading_reports_nothing() -> None:
    """An empty reading carries no value, unit, function or overload flag."""
    reading = Reading()

    assert reading.value is None
    assert reading.unit is None
    assert reading.function is None
    assert reading.overload is None
    assert reading.raw == ""


def test_zero_reading_is_distinct_from_an_unreported_one() -> None:
    """``0.0`` is a measurement; ``None`` is the absence of one."""
    measured = Reading(value=0.0, unit="V", overload=False)

    assert measured.value == 0.0
    assert measured.value is not None
    assert measured.overload is False
    assert Reading().value is None


def test_reading_is_frozen() -> None:
    """A reading cannot be mutated in place."""
    reading = Reading(value=1.0)

    with pytest.raises(AttributeError, match="immutable type"):
        reading.value = 2.0


def test_unknown_reading_keyword_is_rejected() -> None:
    """A misspelt reading field fails at construction."""
    with pytest.raises(TypeError):
        Reading(values=1.0)
