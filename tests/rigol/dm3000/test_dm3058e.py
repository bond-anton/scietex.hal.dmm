"""Tests for the DM3058E model binding."""

import pytest

try:
    from src.scietex.hal.dmm.base import (
        Access,
        InputImpedance,
        MeasurementFunction,
    )
    from src.scietex.hal.dmm.rigol.dm3000 import (
        DM3000,
        DM3058E,
        DM3058E_CAPABILITIES,
        RANGES,
    )
except ImportError:
    from scietex.hal.dmm.base import (
        Access,
        InputImpedance,
        MeasurementFunction,
    )
    from scietex.hal.dmm.rigol.dm3000 import (
        DM3000,
        DM3058E,
        DM3058E_CAPABILITIES,
        RANGES,
    )

from fakes import FakeDmmServer, FakeTransport


def test_model_and_inheritance() -> None:
    """The model overrides the generic driver's identity and capabilities."""
    assert DM3058E.MODEL == "DM3058E"
    assert DM3058E.capabilities is DM3058E_CAPABILITIES
    assert issubclass(DM3058E, DM3000)


def test_every_function_is_supported() -> None:
    """All eleven functions the enum knows are selectable."""
    assert DM3058E_CAPABILITIES.measurement.functions == tuple(MeasurementFunction)
    for function in MeasurementFunction:
        assert DM3058E_CAPABILITIES.measurement.supports(function)


def test_range_tables_are_the_verified_tables() -> None:
    """The capability set reuses the module range table unchanged."""
    assert DM3058E_CAPABILITIES.measurement.ranges == RANGES


def test_rate_is_readable_and_writable() -> None:
    """The integration rate round-trips on this model."""
    assert DM3058E_CAPABILITIES.measurement.rate == Access(read=True, write=True)


def test_auto_range_is_write_only() -> None:
    """The device has no auto-range query."""
    assert DM3058E_CAPABILITIES.measurement.auto_range == Access(read=False, write=True)


def test_input_impedance_is_write_only_with_two_options() -> None:
    """The impedance can be set to 10 MΩ or 10 GΩ but not read back."""
    impedance = DM3058E_CAPABILITIES.input_impedance

    assert impedance.access == Access(read=False, write=True)
    assert impedance.options == (InputImpedance.MEG10, InputImpedance.GIG10)
    assert bool(impedance) is True


def test_identity_and_error_queue_are_read_only() -> None:
    """Identifying and draining the queue never write."""
    assert DM3058E_CAPABILITIES.identity == Access(read=True, write=False)
    assert DM3058E_CAPABILITIES.error_queue == Access(read=True, write=False)


def test_command_set_is_readable_and_writable() -> None:
    """Connect writes the dialect and the snapshot reads it back."""
    assert DM3058E_CAPABILITIES.command_set == Access(read=True, write=True)


def test_specifications_come_from_the_manual() -> None:
    """The static limits match the verified data sheet values."""
    specifications = DM3058E_CAPABILITIES.specifications

    assert specifications.digits == 5.5
    assert specifications.max_dcv_v == 1000.0
    assert specifications.max_acv_v == 750.0
    assert specifications.max_current_a == 10.0
    assert specifications.max_resistance_ohm == 100e6
    assert specifications.best_dcv_resolution_v == pytest.approx(100e-9)
    assert specifications.continuity_max_ohm == 2000.0
    assert specifications.diode_max_v == 2.0


@pytest.mark.asyncio
async def test_connect_accepts_the_matching_model() -> None:
    """The verified identity verifies as this model."""
    server = FakeDmmServer(model="DM3058E")
    meter = DM3058E(server)

    assert await meter.connect() is True


@pytest.mark.asyncio
async def test_connect_rejects_a_sibling_model() -> None:
    """A DM3068 is a different model even though it shares the dialect."""
    transport = FakeTransport(
        {"*IDN?": "Rigol Technologies,DM3068,DM3R000000000,01.01.00.02.03.01"}
    )
    meter = DM3058E(transport)

    assert await meter.connect() is False
