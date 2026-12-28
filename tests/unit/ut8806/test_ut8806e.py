"""Tests for the UT8806E model binding and its capability set."""

import pytest

try:
    from src.scietex.hal.dmm.base import MeasurementFunction
    from src.scietex.hal.dmm.unit.ut8806 import (
        RANGES,
        UT8806,
        UT8806E,
        UT8806E_CAPABILITIES,
        measurable_functions,
    )
except ImportError:
    from scietex.hal.dmm.base import MeasurementFunction
    from scietex.hal.dmm.unit.ut8806 import (
        RANGES,
        UT8806,
        UT8806E,
        UT8806E_CAPABILITIES,
        measurable_functions,
    )

from fakes import FakeTransport


def test_model_matches_the_reported_identity() -> None:
    """The device reports UT8806 in *IDN?, so the model matches that field."""
    assert UT8806E.MODEL == "UT8806"


def test_ut8806e_is_a_ut8806() -> None:
    """The model binding subclasses the generic family driver."""
    assert issubclass(UT8806E, UT8806)


def test_capabilities_cover_every_function() -> None:
    """All eleven functions are selectable and the range table is shared."""
    measurement = UT8806E_CAPABILITIES.measurement
    assert measurement.functions == measurable_functions
    assert measurement.functions == tuple(MeasurementFunction)
    assert measurement.ranges is RANGES


def test_rate_is_not_advertised() -> None:
    """The device exposes NPLC, not the protocol's F/M/S rate."""
    rate = UT8806E_CAPABILITIES.measurement.rate
    assert rate.read is False
    assert rate.write is False


def test_auto_range_is_readable_and_writable() -> None:
    """RANG:AUTO? answers 0/1 and RANG:AUTO ON|OFF sets it."""
    auto_range = UT8806E_CAPABILITIES.measurement.auto_range
    assert auto_range.read is True
    assert auto_range.write is True


def test_command_set_is_not_advertised() -> None:
    """The device has no CMDSET command."""
    command_set = UT8806E_CAPABILITIES.command_set
    assert command_set.read is False
    assert command_set.write is False


def test_input_impedance_is_not_advertised() -> None:
    """The panel exposes it, but there is no SCPI command for it."""
    assert not UT8806E_CAPABILITIES.input_impedance


def test_identity_and_error_queue_are_readable() -> None:
    """Both the identity and the error queue can be read."""
    assert UT8806E_CAPABILITIES.identity.read is True
    assert UT8806E_CAPABILITIES.error_queue.read is True


def test_specifications() -> None:
    """The documented specifications are carried, unknowns stay None."""
    specs = UT8806E_CAPABILITIES.specifications
    assert specs.digits == 6.5
    assert specs.max_dcv_v == 1000.0
    assert specs.max_acv_v == 750.0
    assert specs.max_current_a == 10.0
    assert specs.max_resistance_ohm == 100e6
    assert specs.best_dcv_resolution_v is None
    assert specs.continuity_max_ohm is None
    assert specs.diode_max_v is None


@pytest.mark.asyncio
async def test_connect_accepts_the_real_identity() -> None:
    """The real *IDN? response verifies the model."""
    transport = FakeTransport({"*IDN?": "UNI-T,UT8806,AHM2624330009,SW V0.01.0085"})
    meter = UT8806E(transport)

    assert await meter.connect() is True


@pytest.mark.asyncio
async def test_connect_rejects_a_sibling_model() -> None:
    """A sibling model is not this driver's meter."""
    transport = FakeTransport({"*IDN?": "UNI-T,UT8806X,AHM1,SW 1"})
    meter = UT8806E(transport)

    assert await meter.connect() is False
