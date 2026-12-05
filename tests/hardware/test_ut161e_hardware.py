"""Hardware acceptance tests for the UNI-T UT161E.

These tests drive a physical meter through a CH9329 USB-HID bridge and are
deselected unless ``RUN_HARDWARE_TESTS=1`` is set (see ``tests/conftest.py``).
One session-scoped driver is connected once for the whole module, so every test
shares the same transport and event loop; the fixture restores auto-range and
closes the bridge at teardown.

**Precondition: the rotary dial is on DC V.** The driver cannot move the dial,
so the session fixture skips the module unless ``read_data()`` reports
``MeasurementFunction.DCV``. Turn the dial to DC V before running the suite.

The tests run cheapest and least state-changing first: identity, the dialed
function snapshot, one reading, function-selection rejection, unsupported
accessors, the auto-range and range round-trips, a rejected range index, reset,
reset from MIN/MAX, recovery and throughput.

The hidraw node is normally root-owned, so the suite runs as root. The node is
located from the CH9329 vendor/product pair unless ``DMM_HIDRAW_DEVICE`` names
it explicitly:

    sudo -n env RUN_HARDWARE_TESTS=1 .venv/bin/pytest -m hardware -q

To point at a specific node:

    sudo -n env RUN_HARDWARE_TESTS=1 DMM_HIDRAW_DEVICE=/dev/hidraw7 \
        .venv/bin/pytest -m hardware -q
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import pytest
import pytest_asyncio

try:
    from src.scietex.hal.dmm.base import MeasurementFunction, RangeSelector
    from src.scietex.hal.dmm.transport.ch9329 import Ch9329Device
    from src.scietex.hal.dmm.unit.ut161.codes import RANGES_BY_MODE
    from src.scietex.hal.dmm.unit.ut161.ut161e import UT161E
except ImportError:
    from scietex.hal.dmm.base import MeasurementFunction, RangeSelector
    from scietex.hal.dmm.transport.ch9329 import Ch9329Device
    from scietex.hal.dmm.unit.ut161.codes import RANGES_BY_MODE
    from scietex.hal.dmm.unit.ut161.ut161e import UT161E

pytestmark = [
    pytest.mark.hardware,
    pytest.mark.asyncio(loop_scope="session"),
]

THROUGHPUT_READINGS = 20
"""Number of measurements taken by the throughput test."""

THROUGHPUT_BUDGET_SECONDS = 4.0
"""Wall-clock budget for the throughput test, from the device's ~95 ms per read."""

_DCV_MODE = 0x02
"""The mode byte of the DC voltage dial position."""


@dataclass(frozen=True, slots=True)
class HardwareSession:
    """The connected meter and the result its ``connect()`` call reported."""

    meter: UT161E
    connected: bool | None


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def connected_meter(hidraw_path: str) -> HardwareSession:
    """Connect one UT161E for the module and restore auto-range afterwards."""
    meter = UT161E(Ch9329Device(hidraw_path))
    connected = await meter.connect()
    try:
        state = await meter.read_data()
        if state.function is not MeasurementFunction.DCV:
            pytest.skip("the UT161E hardware suite requires the rotary dial on DC V")
        yield HardwareSession(meter=meter, connected=connected)
    finally:
        try:
            await meter.reset()
        except Exception:
            # Teardown reset is best-effort: a failure here must not mask a test
            # failure or the skip that triggered teardown.
            pass
        finally:
            await meter.close()


async def test_connect_identifies_the_model_and_capabilities(
    connected_meter: HardwareSession,
) -> None:
    """``connect()`` verifies the model and the class-level capability set."""
    session = connected_meter

    assert session.connected is True, (
        "connect() must report True after matching the name frame to UT161E"
    )
    identity = await session.meter.identify()
    assert identity.model == "UT161E", (
        f"the name frame must report model UT161E, got {identity.model!r}"
    )
    assert identity.vendor == "UNI-T", (
        f"identify() must report vendor UNI-T, got {identity.vendor!r}"
    )
    assert identity.serial == "", (
        f"identify() must report an empty serial, got {identity.serial!r}"
    )
    assert identity.firmware == "", (
        f"identify() must report empty firmware, got {identity.firmware!r}"
    )
    assert session.meter.capabilities is UT161E.capabilities, (
        "capabilities must be the class-level UT161E capability set"
    )


async def test_read_data_reports_the_dialed_function(
    connected_meter: HardwareSession,
) -> None:
    """One frame reports the dialed function, range and auto-range switch."""
    state = await connected_meter.meter.read_data()

    assert state.function is MeasurementFunction.DCV, (
        f"read_data().function must be DCV with the dial on DC V, "
        f"got {state.function!r}"
    )
    assert isinstance(state.range_index, int), (
        f"read_data().range_index must be an int frame field, got {state.range_index!r}"
    )
    assert isinstance(state.auto_range, bool), (
        f"read_data().auto_range must be a bool frame field, got {state.auto_range!r}"
    )
    assert state.rate is None, (
        f"read_data().rate must be None (no rate in the frame), got {state.rate!r}"
    )
    assert state.input_impedance is None, (
        "read_data().input_impedance must be None (no impedance in the frame), "
        f"got {state.input_impedance!r}"
    )
    assert state.command_set is None, (
        "read_data().command_set must be None (no command set in the frame), "
        f"got {state.command_set!r}"
    )
    assert state.trigger_source is None, (
        "read_data().trigger_source must be None (no trigger source in the frame), "
        f"got {state.trigger_source!r}"
    )


async def test_measure_returns_a_reading(connected_meter: HardwareSession) -> None:
    """One ``measure()`` returns a DCV reading with the seven-char raw field."""
    reading = await connected_meter.meter.measure()

    assert reading.function is MeasurementFunction.DCV, (
        f"measure().function must be DCV with the dial on DC V, "
        f"got {reading.function!r}"
    )
    assert reading.unit == "V", f"measure().unit must be 'V', got {reading.unit!r}"
    assert reading.overload in (True, False), (
        f"measure().overload must be a bool, got {reading.overload!r}"
    )
    assert len(reading.raw) == 7, (
        f"measure().raw must be the seven-character display field, got {reading.raw!r}"
    )
    if reading.overload is False:
        assert reading.value is not None, (
            "a non-overloaded reading must carry a numeric value, "
            f"got {reading.value!r} with overload {reading.overload!r}"
        )
    else:
        assert reading.value is None, (
            "an overloaded reading must carry no numeric value, "
            f"got {reading.value!r} with overload {reading.overload!r}"
        )


async def test_measure_accepts_the_current_function_and_rejects_another(
    connected_meter: HardwareSession,
) -> None:
    """``measure`` accepts the dialed DCV and rejects a different function."""
    meter = connected_meter.meter

    reading = await meter.measure(MeasurementFunction.DCV)
    assert reading.function is MeasurementFunction.DCV, (
        f"measure(DCV) must return a DCV reading, got {reading.function!r}"
    )

    with pytest.raises(NotImplementedError):
        await meter.measure(MeasurementFunction.ACV)


async def test_function_selection_is_unsupported(
    connected_meter: HardwareSession,
) -> None:
    """``get_function`` and ``set_function`` raise for the dialed meter."""
    meter = connected_meter.meter

    with pytest.raises(NotImplementedError) as get_error:
        await meter.get_function()
    assert "measurement.functions" in str(get_error.value), (
        "get_function() must name capability measurement.functions, "
        f"got {str(get_error.value)!r}"
    )

    with pytest.raises(NotImplementedError) as set_error:
        await meter.set_function(MeasurementFunction.DCV)
    assert "measurement.functions" in str(set_error.value), (
        "set_function() must name capability measurement.functions, "
        f"got {str(set_error.value)!r}"
    )


async def test_unsupported_accessors_raise(
    connected_meter: HardwareSession,
) -> None:
    """The error queue, rate and impedance accessors raise for this model."""
    meter = connected_meter.meter

    with pytest.raises(NotImplementedError):
        await meter.read_errors()
    with pytest.raises(NotImplementedError):
        await meter.get_rate()
    with pytest.raises(NotImplementedError):
        await meter.get_input_impedance()


async def test_auto_range_round_trip(connected_meter: HardwareSession) -> None:
    """``set_auto_range`` switches the frame's auto-range flag both ways."""
    meter = connected_meter.meter

    await meter.set_auto_range(False)
    locked = await meter.read_data()
    assert locked.auto_range is False, (
        "after set_auto_range(False) read_data().auto_range must be False, "
        f"got {locked.auto_range!r}"
    )

    await meter.set_auto_range(True)
    released = await meter.read_data()
    assert released.auto_range is True, (
        "after set_auto_range(True) read_data().auto_range must be True, "
        f"got {released.auto_range!r}"
    )


async def test_range_round_trip(connected_meter: HardwareSession) -> None:
    """Each range sentinel drives the frame to the matching fixed index."""
    meter = connected_meter.meter
    indices = [item.index for item in RANGES_BY_MODE[_DCV_MODE]]
    lowest, highest = min(indices), max(indices)

    await meter.set_range(RangeSelector.MIN)
    minimum = await meter.get_range()
    state = await meter.read_data()
    assert state.auto_range is False, (
        "after set_range(MIN) read_data().auto_range must be False, "
        f"got {state.auto_range!r}"
    )
    assert minimum == lowest, (
        f"after set_range(MIN) get_range() must be {lowest}, got {minimum}"
    )

    await meter.set_range(RangeSelector.MAX)
    maximum = await meter.get_range()
    assert maximum == highest, (
        f"after set_range(MAX) get_range() must be {highest}, got {maximum}"
    )

    await meter.set_range(RangeSelector.DEF)
    defaulted = await meter.read_data()
    assert defaulted.auto_range is True, (
        "after set_range(DEF) read_data().auto_range must be True, "
        f"got {defaulted.auto_range!r}"
    )

    try:
        await meter.set_auto_range(False)
        await meter.set_range(minimum)
        restored = await meter.get_range()
        assert restored == minimum, (
            f"after set_range({minimum}) get_range() must answer {minimum}, "
            f"got {restored}"
        )
    finally:
        await meter.set_auto_range(True)


async def test_set_range_rejects_an_out_of_table_index(
    connected_meter: HardwareSession,
) -> None:
    """A range index the DCV table lacks fails before reaching the meter."""
    meter = connected_meter.meter

    with pytest.raises(ValueError):
        await meter.set_range(99)

    reading = await meter.measure()
    assert reading.unit is not None, (
        "the meter must still answer a measurement after a rejected range 99, "
        f"got unit {reading.unit!r}"
    )


async def test_reset_restores_auto_range(connected_meter: HardwareSession) -> None:
    """``reset()`` leaves the meter on auto-range."""
    meter = connected_meter.meter

    await meter.set_auto_range(False)
    await meter.reset()

    state = await meter.read_data()
    assert state.auto_range is True, (
        f"after reset() read_data().auto_range must be True, got {state.auto_range!r}"
    )


async def test_reset_exits_min_max(connected_meter: HardwareSession) -> None:
    """``reset()`` leaves MIN/MAX and restores auto-range."""
    meter = connected_meter.meter

    # MIN/MAX entry has no public API, so press the protocol command directly.
    await meter._send_command(0x41)
    try:
        tracking = await meter.read_data()
        assert tracking.auto_range is False, (
            "entering MIN/MAX must hold the range manual, "
            f"got auto_range={tracking.auto_range!r}"
        )

        await meter.reset()

        state = await meter.read_data()
        assert state.auto_range is True, (
            "after reset() read_data().auto_range must be True; MIN/MAX holds "
            "the range manual, so a True flag also proves MIN/MAX was left, "
            f"got auto_range={state.auto_range!r}"
        )
    finally:
        # Leave MIN/MAX even when an assertion fails, so the shared meter is
        # clean for the tests that follow; 0x42 is a no-op when not tracking.
        await meter._send_command(0x42)


async def test_recover_keeps_the_transport_usable(
    connected_meter: HardwareSession,
) -> None:
    """``recover()`` recycles the bridge and the meter still reports DCV."""
    meter = connected_meter.meter

    await meter.recover()

    state = await meter.read_data()
    assert state.function is MeasurementFunction.DCV, (
        f"after recover() read_data() must still report DCV, got {state.function!r}"
    )


async def test_throughput(connected_meter: HardwareSession) -> None:
    """Twenty consecutive readings stay inside the wall-clock budget."""
    meter = connected_meter.meter

    started = time.monotonic()
    readings = [await meter.measure() for _ in range(THROUGHPUT_READINGS)]
    elapsed = time.monotonic() - started

    for index, reading in enumerate(readings):
        assert reading.unit is not None, (
            f"reading {index} of {THROUGHPUT_READINGS} must carry a unit, "
            f"got {reading.unit!r}"
        )
    assert elapsed < THROUGHPUT_BUDGET_SECONDS, (
        f"{THROUGHPUT_READINGS} readings took {elapsed:.3f} s, "
        f"expected under {THROUGHPUT_BUDGET_SECONDS:.1f} s"
    )
