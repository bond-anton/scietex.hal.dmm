"""Hardware acceptance tests for the UNI-T UT8806E.

These tests drive a physical meter and are deselected unless
``RUN_HARDWARE_TESTS=1`` is set (see ``tests/conftest.py``). One session-scoped
driver is connected once for the whole module, so every test shares the same
transport and event loop; the fixture restores the instrument to DCV and closes
the transport at teardown.

The transport is chosen by ``DMM_TRANSPORT``: ``usbtmc`` (the default) drives
``/dev/usbtmc0``, ``serial`` drives ``/dev/ttyUSB0`` at 9600 baud, ``tcp``
connects to the SCPI raw socket on port 5025, ``vxi11`` opens a VXI-11 link.
The node can be overridden with ``DMM_USBTMC_DEVICE`` or ``DMM_SERIAL_DEVICE``;
the TCP endpoint with ``DMM_TCP_HOST`` and ``DMM_TCP_PORT``; the VXI-11
endpoint with ``DMM_VXI11_HOST`` and ``DMM_VXI11_DEVICE``.

The tests run cheapest and least state-changing first: identity, error queue,
function sweep, range tables, rejected range, a floating-input reading, the
auto-range switch, reset and recovery.

The device node is normally group-owned by ``dialout``, so the suite runs as a
member of that group:

    RUN_HARDWARE_TESTS=1 .venv/bin/pytest -m hardware -q
    RUN_HARDWARE_TESTS=1 DMM_TRANSPORT=serial .venv/bin/pytest -m hardware -q
    RUN_HARDWARE_TESTS=1 DMM_TRANSPORT=tcp .venv/bin/pytest -m hardware -q
    RUN_HARDWARE_TESTS=1 DMM_TRANSPORT=vxi11 .venv/bin/pytest -m hardware -q
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import pytest
import pytest_asyncio

try:
    from src.scietex.hal.dmm.base import MeasurementFunction, RangeSelector
    from src.scietex.hal.dmm.transport.serial import SerialDevice
    from src.scietex.hal.dmm.transport.tcp import TcpDevice
    from src.scietex.hal.dmm.transport.usbtmc import UsbtmcDevice
    from src.scietex.hal.dmm.transport.vxi11 import Vxi11Device
    from src.scietex.hal.dmm.unit.ut8806 import RANGES, UT8806E, unit_for
except ImportError:
    from scietex.hal.dmm.base import MeasurementFunction, RangeSelector
    from scietex.hal.dmm.transport.serial import SerialDevice
    from scietex.hal.dmm.transport.tcp import TcpDevice
    from scietex.hal.dmm.transport.usbtmc import UsbtmcDevice
    from scietex.hal.dmm.transport.vxi11 import Vxi11Device
    from scietex.hal.dmm.unit.ut8806 import RANGES, UT8806E, unit_for

pytestmark = [
    pytest.mark.hardware,
    pytest.mark.asyncio(loop_scope="session"),
]


@dataclass(frozen=True, slots=True)
class HardwareSession:
    """The connected meter and the result its ``connect()`` call reported."""

    meter: UT8806E
    connected: bool | None


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def connected_meter(  # noqa: PLR0913, PLR0917 - one fixture per endpoint
    usbtmc_path: str,
    serial_path: str,
    tcp_host: str,
    tcp_port: int,
    vxi11_host: str,
    vxi11_device: str,
) -> HardwareSession:
    """Connect one UT8806E for the module and restore defaults afterwards."""
    transport = os.environ.get("DMM_TRANSPORT", "usbtmc").lower()
    if transport == "serial":
        device = SerialDevice(serial_path)
    elif transport == "tcp":
        device = TcpDevice(tcp_host, tcp_port)
    elif transport == "vxi11":
        device = Vxi11Device(vxi11_host, vxi11_device)
    elif transport == "usbtmc":
        device = UsbtmcDevice(usbtmc_path)
    else:
        raise pytest.UsageError(
            "DMM_TRANSPORT must be 'usbtmc', 'serial', 'tcp' or 'vxi11', "
            f"got {transport!r}"
        )
    meter = UT8806E(device)
    connected = await meter.connect()
    try:
        yield HardwareSession(meter=meter, connected=connected)
    finally:
        try:
            await meter.reset()
            await meter.set_function(MeasurementFunction.DCV)
        finally:
            await meter.close()


async def test_connect_identifies_the_model_and_capabilities(
    connected_meter: HardwareSession,
) -> None:
    """``connect()`` verifies the model and the class-level capability set."""
    session = connected_meter

    assert session.connected is True, (
        "connect() must report True after matching the *IDN? model to UT8806"
    )
    identity = await session.meter.identify()
    assert identity.model == "UT8806", (
        f"*IDN? model must be UT8806, got {identity.model!r}"
    )
    assert session.meter.capabilities is UT8806E.capabilities, (
        "capabilities must be the class-level UT8806E capability set"
    )


async def test_error_queue_is_clean_after_connect(
    connected_meter: HardwareSession,
) -> None:
    """A connect leaves ``SYST:ERR:NEXT?`` empty."""
    errors = await connected_meter.meter.read_errors()

    assert errors == (), f"SYST:ERR:NEXT? after connect must be empty, got {errors!r}"


async def test_every_function_selects_measures_and_drains(
    connected_meter: HardwareSession,
) -> None:
    """All eleven functions round-trip through ``FUNC`` and ``MEAS``."""
    meter = connected_meter.meter

    for function in MeasurementFunction:
        await meter.set_function(function)
        selected = await meter.get_function()
        assert selected is function, (
            f'FUNC "{function.value}" then FUNC? must answer {function.name}, '
            f"got {selected.name}"
        )
        reading = await meter.measure()
        assert reading.unit == unit_for(function), (
            f"MEAS:{function.value}? unit must be {unit_for(function)!r}, "
            f"got {reading.unit!r}"
        )
        errors = await meter.read_errors()
        assert errors == (), (
            f'SYST:ERR:NEXT? after FUNC "{function.value}" and '
            f"MEAS:{function.value}? must be empty, got {errors!r}"
        )

    await meter.set_function(MeasurementFunction.DCV)


async def test_range_round_trip_for_every_table(
    connected_meter: HardwareSession,
) -> None:
    """Every device range index round-trips per function and drains clean."""
    meter = connected_meter.meter

    for function, table in RANGES.items():
        for entry in table:
            await meter.set_range(entry.index, function)
            selected = await meter.get_range(function)
            assert selected == entry.index, (
                f"{function.value}:RANG {entry.full_scale} then "
                f"{function.value}:RANG? must answer index {entry.index}, "
                f"got {selected}"
            )
            errors = await meter.read_errors()
            assert errors == (), (
                f"SYST:ERR:NEXT? after {function.value}:RANG {entry.index} "
                f"must be empty, got {errors!r}"
            )

    for function, table in RANGES.items():
        if table:
            await meter.set_range(RangeSelector.DEF, function)
    await meter.set_function(MeasurementFunction.DCV)


async def test_out_of_table_range_raises_without_touching_the_device(
    connected_meter: HardwareSession,
) -> None:
    """A range index the table lacks fails before anything reaches the meter."""
    meter = connected_meter.meter
    await meter.set_function(MeasurementFunction.DCV)

    with pytest.raises(ValueError, match="range index 99"):
        await meter.set_range(99, MeasurementFunction.DCV)

    reading = await meter.measure(MeasurementFunction.DCV)
    assert reading.unit == "V", (
        "MEAS:VOLT:DC? must still answer after a rejected range 99"
    )


async def test_floating_input_on_the_lowest_dcv_range_is_a_reading(
    connected_meter: HardwareSession,
) -> None:
    """An open 200 mV input reads a value; a normal reading is not overloaded."""
    meter = connected_meter.meter
    await meter.set_function(MeasurementFunction.DCV)
    await meter.set_range(0, MeasurementFunction.DCV)

    floating = await meter.measure()

    assert floating.unit == "V", "MEAS:VOLT:DC? on range 0 must carry unit V"
    if not floating.overload:
        assert floating.value is not None, (
            "a non-overloaded reading must carry a numeric value"
        )

    await meter.set_range(RangeSelector.DEF, MeasurementFunction.DCV)
    normal = await meter.measure()

    assert normal.value is not None, "MEAS:VOLT:DC? on the default range returned None"
    assert normal.overload is False, (
        "a finite MEAS:VOLT:DC? reading below the overload sentinel must set "
        f"overload False, got {normal.overload!r}"
    )


async def test_auto_range_round_trip(connected_meter: HardwareSession) -> None:
    """``set_auto_range`` switches the reported auto-range flag both ways."""
    meter = connected_meter.meter
    await meter.set_function(MeasurementFunction.DCV)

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


async def test_reset_restores_defaults(connected_meter: HardwareSession) -> None:
    """``*RST`` returns DCV and leaves the error queue empty."""
    meter = connected_meter.meter

    await meter.reset()

    function = await meter.get_function()
    assert function is MeasurementFunction.DCV, (
        f"after *RST FUNC? must answer DCV, got {function.name}"
    )
    errors = await meter.read_errors()
    assert errors == (), f"SYST:ERR:NEXT? after *RST must be empty, got {errors!r}"


async def test_recover_leaves_the_meter_responsive(
    connected_meter: HardwareSession,
) -> None:
    """``recover()`` reopens the pipe and the meter still measures."""
    meter = connected_meter.meter

    await meter.recover()

    reading = await meter.measure(MeasurementFunction.DCV)
    assert reading.unit == "V", "MEAS:VOLT:DC? must still answer after recover()"
