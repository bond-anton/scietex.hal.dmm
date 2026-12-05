"""Hardware acceptance tests for the RIGOL DM3058E.

These tests drive a physical meter over USBTMC and are deselected unless
``RUN_HARDWARE_TESTS=1`` is set (see ``tests/conftest.py``). One session-scoped
driver is connected once for the whole module, so every test shares the same
transport and event loop; the fixture restores the instrument to DCV, FAST,
auto-range on and closes the transport at teardown.

The tests run cheapest and least state-changing first: identity, error queue,
function sweep, range tables, rate, rejected range, a floating-input reading,
throughput, the auto-range switch, reset and recovery.

The device node is root-owned, so the suite runs as root:

    sudo -n env RUN_HARDWARE_TESTS=1 .venv/bin/pytest -m hardware -q
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import pytest
import pytest_asyncio

try:
    from src.scietex.hal.dmm.base import MeasurementFunction, RangeSelector, Rate
    from src.scietex.hal.dmm.rigol.dm3000 import DM3058E, RANGES, unit_for
    from src.scietex.hal.dmm.transport.usbtmc import UsbtmcDevice
except ImportError:
    from scietex.hal.dmm.base import MeasurementFunction, RangeSelector, Rate
    from scietex.hal.dmm.rigol.dm3000 import DM3058E, RANGES, unit_for
    from scietex.hal.dmm.transport.usbtmc import UsbtmcDevice

pytestmark = [
    pytest.mark.hardware,
    pytest.mark.asyncio(loop_scope="session"),
]

THROUGHPUT_READINGS = 100
"""Number of measurements taken by the throughput test."""

THROUGHPUT_BUDGET_SECONDS = 2.0
"""Wall-clock budget for the throughput test, from the device's ~124 rdg/s."""


@dataclass(frozen=True, slots=True)
class HardwareSession:
    """The connected meter and the result its ``connect()`` call reported."""

    meter: DM3058E
    connected: bool | None


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def connected_meter(usbtmc_path: str) -> HardwareSession:
    """Connect one DM3058E for the module and restore defaults afterwards."""
    meter = DM3058E(UsbtmcDevice(usbtmc_path))
    connected = await meter.connect()
    try:
        yield HardwareSession(meter=meter, connected=connected)
    finally:
        try:
            await meter.reset()
            await meter.set_function(MeasurementFunction.DCV)
            await meter.set_rate(Rate.FAST, MeasurementFunction.DCV)
            await meter.set_auto_range(True)
        finally:
            await meter.close()


async def test_connect_identifies_the_model_and_capabilities(
    connected_meter: HardwareSession,
) -> None:
    """``connect()`` verifies the model and the class-level capability set."""
    session = connected_meter

    assert session.connected is True, (
        "connect() must report True after matching the *IDN? model to DM3058E"
    )
    identity = await session.meter.identify()
    assert identity.model == "DM3058E", (
        f"*IDN? model must be DM3058E, got {identity.model!r}"
    )
    assert session.meter.capabilities is DM3058E.capabilities, (
        "capabilities must be the class-level DM3058E capability set"
    )


async def test_error_queue_is_clean_after_connect(
    connected_meter: HardwareSession,
) -> None:
    """A connect leaves ``SYST:ERR?`` empty."""
    errors = await connected_meter.meter.read_errors()

    assert errors == (), f"SYST:ERR? after connect must be empty, got {errors!r}"


async def test_every_function_selects_measures_and_drains(
    connected_meter: HardwareSession,
) -> None:
    """All eleven functions round-trip through ``:FUNC`` and ``:MEAS``."""
    meter = connected_meter.meter

    for function in MeasurementFunction:
        await meter.set_function(function)
        selected = await meter.get_function()
        assert selected is function, (
            f":FUNC:{function.value} then :FUNC? must answer {function.name}, "
            f"got {selected.name}"
        )
        reading = await meter.measure()
        assert reading.value is not None, (
            f":MEAS:{function.value}? must return a numeric value, got None"
        )
        assert reading.unit == unit_for(function), (
            f":MEAS:{function.value}? unit must be {unit_for(function)!r}, "
            f"got {reading.unit!r}"
        )
        errors = await meter.read_errors()
        assert errors == (), (
            f"SYST:ERR? after :FUNC:{function.value} and :MEAS:{function.value}? "
            f"must be empty, got {errors!r}"
        )

    await meter.set_function(MeasurementFunction.DCV)


async def test_range_round_trip_for_every_table(
    connected_meter: HardwareSession,
) -> None:
    """Every device range index round-trips per function and drains clean."""
    meter = connected_meter.meter

    aci_ranges = RANGES[MeasurementFunction.ACI]
    assert len(aci_ranges) == 4, (
        f"ACI range table must have exactly four entries, got {len(aci_ranges)}"
    )

    for function, table in RANGES.items():
        for entry in table:
            await meter.set_range(entry.index, function)
            selected = await meter.get_range(function)
            assert selected == entry.index, (
                f":MEAS:{function.value} {entry.index} then "
                f":MEAS:{function.value}:RANGe? must answer {entry.index}, "
                f"got {selected}"
            )
            errors = await meter.read_errors()
            assert errors == (), (
                f"SYST:ERR? after :MEAS:{function.value} {entry.index} must be "
                f"empty, got {errors!r}"
            )

    for function, table in RANGES.items():
        if table:
            await meter.set_range(RangeSelector.DEF, function)
    await meter.set_function(MeasurementFunction.DCV)


async def test_rate_round_trip_on_dcv(connected_meter: HardwareSession) -> None:
    """``:RATE:VOLT:DC`` accepts F, M and S and reads each back."""
    meter = connected_meter.meter
    await meter.set_function(MeasurementFunction.DCV)

    for rate in (Rate.FAST, Rate.MEDIUM, Rate.SLOW):
        await meter.set_rate(rate, MeasurementFunction.DCV)
        selected = await meter.get_rate(MeasurementFunction.DCV)
        assert selected is rate, (
            f":RATE:VOLT:DC {rate.value} then :RATE:VOLT:DC? must answer "
            f"{rate.name}, got {selected.name}"
        )

    await meter.set_rate(Rate.FAST, MeasurementFunction.DCV)


async def test_out_of_table_range_raises_without_touching_the_device(
    connected_meter: HardwareSession,
) -> None:
    """A range index the table lacks fails before anything reaches the meter."""
    meter = connected_meter.meter
    await meter.set_function(MeasurementFunction.DCV)

    with pytest.raises(ValueError, match="range index 99"):
        await meter.set_range(99, MeasurementFunction.DCV)

    reading = await meter.measure(MeasurementFunction.DCV)
    assert reading.value is not None, (
        ":MEAS:VOLT:DC? must still answer after a rejected :MEAS:VOLT:DC 99"
    )


async def test_floating_input_on_the_lowest_dcv_range_is_a_reading(
    connected_meter: HardwareSession,
) -> None:
    """An open 200 mV input reads a value; a normal reading is not overloaded.

    A fully open 200 mV input floats: it usually reports a sub-1 V pickup but
    can momentarily rail to the ``9.000000E+15`` sentinel. The sentinel is not a
    genuine over-range here, so the magnitude check applies only to a
    non-sentinel reading, and the flag logic is asserted on a normal reading.
    """
    meter = connected_meter.meter
    await meter.set_function(MeasurementFunction.DCV)
    await meter.set_range(0, MeasurementFunction.DCV)

    floating = await meter.measure()

    assert floating.value is not None, ":MEAS:VOLT:DC? on range 0 returned None"
    if not floating.overload:
        assert abs(floating.value) < 1.0, (
            ":MEAS:VOLT:DC? on the 200 mV range (index 0) with an open input "
            "must stay below 1 V when it does not report the sentinel, got "
            f"{floating.value!r}"
        )

    await meter.set_range(RangeSelector.DEF, MeasurementFunction.DCV)
    normal = await meter.measure()

    assert normal.value is not None, ":MEAS:VOLT:DC? on the default range returned None"
    assert abs(normal.value) < 1.0, (
        ":MEAS:VOLT:DC? on the default DCV range with an open input must stay "
        f"below 1 V, got {normal.value!r}"
    )
    assert normal.overload is False, (
        "a finite :MEAS:VOLT:DC? reading below the overload sentinel must set "
        f"overload False, got {normal.overload!r}"
    )


async def test_repeated_measurement_meets_the_fast_rate(
    connected_meter: HardwareSession,
) -> None:
    """One hundred ``:MEAS:VOLT:DC?`` reads on a preselected DCV fit the budget."""
    meter = connected_meter.meter
    await meter.set_function(MeasurementFunction.DCV)
    await meter.set_rate(Rate.FAST, MeasurementFunction.DCV)
    await meter.set_range(RangeSelector.DEF, MeasurementFunction.DCV)

    started = time.perf_counter()
    for _ in range(THROUGHPUT_READINGS):
        await meter.measure()
    elapsed = time.perf_counter() - started

    errors = await meter.read_errors()
    assert errors == (), (
        f"SYST:ERR? after {THROUGHPUT_READINGS} measurements must be empty, "
        f"got {errors!r}"
    )
    assert elapsed < THROUGHPUT_BUDGET_SECONDS, (
        f"{THROUGHPUT_READINGS} x :MEAS:VOLT:DC? at :RATE:VOLT:DC F took "
        f"{elapsed:.3f} s, expected under {THROUGHPUT_BUDGET_SECONDS:.1f} s"
    )

    # The configure-then-measure convenience re-sends :FUNC:VOLT:DC on every
    # call and is deliberately slower; it must still return a valid reading.
    configured = await meter.measure(MeasurementFunction.DCV)
    assert configured.value is not None, (
        "measure(MeasurementFunction.DCV) must still return a numeric value"
    )


async def test_auto_range_switches_without_error(
    connected_meter: HardwareSession,
) -> None:
    """Both ``:MEAS AUTO`` and ``:MEAS MANU`` succeed; there is no query."""
    meter = connected_meter.meter

    await meter.set_auto_range(True)
    errors_on = await meter.read_errors()
    assert errors_on == (), (
        f"SYST:ERR? after :MEAS AUTO must be empty, got {errors_on!r}"
    )

    await meter.set_auto_range(False)
    errors_off = await meter.read_errors()
    assert errors_off == (), (
        f"SYST:ERR? after :MEAS MANU must be empty, got {errors_off!r}"
    )

    state = await meter.read_data()
    assert state.auto_range is None, (
        "read_data().auto_range must be None because the device has no "
        f"auto-range query, got {state.auto_range!r}"
    )


async def test_reset_restores_defaults(connected_meter: HardwareSession) -> None:
    """``*RST`` returns DCV and its factory SLOW rate, error queue empty.

    ``*RST`` on firmware 01.01.00.02.03.01 resets DCV integration to SLOW
    (2.5 rdg/s); ``*CLS`` and ``CMDSET RIGOL`` leave that value in place.
    """
    meter = connected_meter.meter

    await meter.reset()

    function = await meter.get_function()
    assert function is MeasurementFunction.DCV, (
        f"after *RST :FUNC? must answer DCV, got {function.name}"
    )
    rate = await meter.get_rate(MeasurementFunction.DCV)
    assert rate is Rate.SLOW, (
        f"after *RST :RATE:VOLT:DC? must answer SLOW, got {rate.name}"
    )
    errors = await meter.read_errors()
    assert errors == (), f"SYST:ERR? after *RST must be empty, got {errors!r}"


async def test_recover_leaves_the_meter_responsive(
    connected_meter: HardwareSession,
) -> None:
    """``recover()`` reopens the pipe and the meter still measures."""
    meter = connected_meter.meter

    await meter.recover()

    reading = await meter.measure(MeasurementFunction.DCV)
    assert reading.value is not None, (
        ":MEAS:VOLT:DC? must answer after recover() reopened the transport"
    )
