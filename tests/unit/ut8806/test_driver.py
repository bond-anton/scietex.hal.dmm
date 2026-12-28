"""Tests for the generic UT8806 driver and its UT8806E binding."""

import pytest

try:
    from src.scietex.hal.dmm.base import (
        DigitalMultimeterProtocol,
        MeasurementFunction,
        RangeSelector,
        ScpiError,
    )
    from src.scietex.hal.dmm.base.errors import UnexpectedResponse
    from src.scietex.hal.dmm.unit.ut8806 import UT8806E
except ImportError:
    from scietex.hal.dmm.base import (
        DigitalMultimeterProtocol,
        MeasurementFunction,
        RangeSelector,
        ScpiError,
    )
    from scietex.hal.dmm.base.errors import UnexpectedResponse
    from scietex.hal.dmm.unit.ut8806 import UT8806E

from fakes import FakeTransport, FakeUt8806Server

NO_ERROR = '0,"No error"'

MEASUREMENTS = [
    (MeasurementFunction.DCV, "V", "MEAS:VOLT:DC?"),
    (MeasurementFunction.ACV, "V", "MEAS:VOLT:AC?"),
    (MeasurementFunction.DCI, "A", "MEAS:CURR:DC?"),
    (MeasurementFunction.ACI, "A", "MEAS:CURR:AC?"),
    (MeasurementFunction.RES2W, "OHM", "MEAS:RES?"),
    (MeasurementFunction.RES4W, "OHM", "MEAS:FRES?"),
    (MeasurementFunction.FREQ, "HZ", "MEAS:FREQ?"),
    (MeasurementFunction.PERIOD, "S", "MEAS:PER?"),
    (MeasurementFunction.CAP, "F", "MEAS:CAP?"),
    (MeasurementFunction.CONT, "OHM", "MEAS:CONT?"),
    (MeasurementFunction.DIODE, "V", "MEAS:DIODe?"),
]


async def connected_server(**kwargs) -> tuple[UT8806E, FakeUt8806Server]:
    """Return a connected UT8806E and the server it talks to."""
    server = FakeUt8806Server(**kwargs)
    meter = UT8806E(server)
    assert await meter.connect() is True
    return meter, server


@pytest.mark.asyncio
async def test_connect_clears_status_and_identifies() -> None:
    """Connect clears the status and verifies the model, with no CMDSET."""
    server = FakeUt8806Server()
    meter = UT8806E(server)

    assert await meter.connect() is True
    assert server.written_texts == ["*CLS"]
    assert server.queried_texts == ["*IDN?"]


@pytest.mark.asyncio
async def test_connect_reports_a_foreign_model() -> None:
    """A device that answers as another model is not this driver's meter."""
    transport = FakeTransport({"*IDN?": "UNI-T,UT8806X,AHM1,SW 1"})
    meter = UT8806E(transport)

    assert await meter.connect() is False


@pytest.mark.asyncio
async def test_connect_reports_an_unverifiable_identity() -> None:
    """An identity that does not split into four fields cannot be verified."""
    transport = FakeTransport({"*IDN?": "garbage"})
    meter = UT8806E(transport)

    assert await meter.connect() is None


@pytest.mark.asyncio
async def test_identify_reuses_the_connected_identity() -> None:
    """The identity parsed during connect is not queried a second time."""
    meter, server = await connected_server()

    identity = await meter.identify()

    assert identity.model == "UT8806"
    assert identity.serial == "AHM2624330009"
    assert server.queried_texts.count("*IDN?") == 1


@pytest.mark.asyncio
async def test_function_round_trip() -> None:
    """A selected function is read back from the device."""
    meter, server = await connected_server()

    await meter.set_function(MeasurementFunction.ACV)

    assert await meter.get_function() is MeasurementFunction.ACV
    assert server.written_texts[-1] == 'FUNC "VOLT:AC"'


@pytest.mark.asyncio
async def test_diode_function_round_trip() -> None:
    """The truncated DIOD token maps back to the diode function."""
    meter, server = await connected_server()

    await meter.set_function(MeasurementFunction.DIODE)

    assert await meter.get_function() is MeasurementFunction.DIODE


@pytest.mark.asyncio
async def test_get_range_maps_full_scale_to_index() -> None:
    """The device reports a full scale, which maps back to the range index."""
    meter, server = await connected_server()
    server.full_scales[MeasurementFunction.DCV] = 20.0

    assert await meter.get_range() == 2


@pytest.mark.asyncio
async def test_get_range_rejects_an_unknown_full_scale() -> None:
    """A full scale that matches no table entry is rejected."""
    meter, server = await connected_server()
    server.full_scales[MeasurementFunction.DCV] = 123.0

    with pytest.raises(UnexpectedResponse):
        await meter.get_range()


@pytest.mark.asyncio
async def test_set_range_switches_to_manual_and_sends_the_full_scale() -> None:
    """A fixed range turns auto-range off, sends the value and drains errors."""
    meter, server = await connected_server()

    await meter.set_range(2)

    assert server.written_texts[-2:] == [
        "VOLT:DC:RANG:AUTO OFF",
        "VOLT:DC:RANG 2.000000E+01",
    ]
    assert server.queried_texts[-1] == "SYST:ERR:NEXT?"
    assert server.full_scales[MeasurementFunction.DCV] == 20.0


@pytest.mark.asyncio
async def test_set_range_accepts_a_sentinel() -> None:
    """MIN/MAX/DEF are forwarded to the device."""
    meter, server = await connected_server()

    await meter.set_range(RangeSelector.MAX)

    assert "VOLT:DC:RANG MAX" in server.written_texts


@pytest.mark.asyncio
async def test_set_range_rejects_an_out_of_table_index() -> None:
    """An out-of-table index raises before anything is written."""
    meter, server = await connected_server()
    before = list(server.written_texts)

    with pytest.raises(ValueError):
        await meter.set_range(99)

    assert server.written_texts == before


@pytest.mark.asyncio
async def test_set_auto_range_round_trip() -> None:
    """Auto-range is written and read back through the snapshot."""
    meter, server = await connected_server()

    await meter.set_auto_range(False)
    state = await meter.read_data()

    assert state.auto_range is False
    assert "VOLT:DC:RANG:AUTO OFF" in server.written_texts


@pytest.mark.asyncio
async def test_set_auto_range_rejects_continuity() -> None:
    """Continuity accepts no range parameter, so auto-range is rejected."""
    meter, server = await connected_server()
    await meter.set_function(MeasurementFunction.CONT)

    with pytest.raises(ValueError):
        await meter.set_auto_range(True)


@pytest.mark.asyncio
@pytest.mark.parametrize(("function", "unit", "query"), MEASUREMENTS)
async def test_measure_every_function(
    function: MeasurementFunction, unit: str, query: str
) -> None:
    """Every function measures with its unit and the right query."""
    meter, server = await connected_server()
    server.values[function] = "+1.23456789E+00"

    reading = await meter.measure(function)

    assert reading.value == pytest.approx(1.23456789)
    assert reading.unit == unit
    assert reading.function is function
    assert reading.overload is False
    assert query in server.queried_texts


@pytest.mark.asyncio
async def test_measure_overload_sentinel() -> None:
    """The 9.9e37 magnitude is reported as an overload with its value."""
    meter, server = await connected_server()
    server.values[MeasurementFunction.DCV] = "+9.90000000E+37"

    reading = await meter.measure(MeasurementFunction.DCV)

    assert reading.value == pytest.approx(9.9e37)
    assert reading.overload is True
    assert reading.raw == "+9.90000000E+37"


@pytest.mark.asyncio
async def test_measure_invalid_marker() -> None:
    """The * marker is reported as an overload with no value."""
    meter, server = await connected_server()
    server.values[MeasurementFunction.DCV] = "*"

    reading = await meter.measure(MeasurementFunction.DCV)

    assert reading.value is None
    assert reading.overload is True
    assert reading.raw == "*"


@pytest.mark.asyncio
async def test_read_data_leaves_unreported_fields_none() -> None:
    """Rate, impedance, command set and trigger source have no query."""
    meter, server = await connected_server()

    state = await meter.read_data()

    assert state.function is MeasurementFunction.DCV
    assert state.range_index == 0
    assert state.auto_range is True
    assert state.rate is None
    assert state.input_impedance is None
    assert state.command_set is None
    assert state.trigger_source is None


@pytest.mark.asyncio
async def test_read_errors_drains_the_queue() -> None:
    """The error queue is drained until the no-error entry."""
    meter, server = await connected_server()
    server.errors.append((-113, "Undefined header"))
    server.errors.append((-222, "Data out of range"))

    errors = await meter.read_errors()

    assert [error.code for error in errors] == [-113, -222]


@pytest.mark.asyncio
async def test_set_function_raises_on_a_rejected_command() -> None:
    """A rejected command surfaces as a ScpiError from the drain."""
    meter, server = await connected_server()
    server.errors.append((-113, "Undefined header"))

    with pytest.raises(ScpiError):
        await meter.set_function(MeasurementFunction.DCV)


@pytest.mark.asyncio
async def test_reset_writes_rst_and_waits_for_opc() -> None:
    """Reset sends *RST and waits for *OPC?; *CLS is not sent."""
    meter, server = await connected_server()
    writes_before = len(server.written_texts)

    await meter.reset()

    assert server.written_texts[writes_before:] == ["*RST"]
    assert server.queried_texts[-1] == "*OPC?"


@pytest.mark.asyncio
async def test_recover_resets_the_transport_and_drains() -> None:
    """Recover resets the pipe, clears status and drains the queue."""
    meter, server = await connected_server()

    await meter.recover()

    assert server.reset_count == 1
    assert server.written_texts[-1] == "*CLS"
    assert server.queried_texts[-1] == "SYST:ERR:NEXT?"


@pytest.mark.asyncio
async def test_unsupported_accessors_raise() -> None:
    """Rate and input impedance are not advertised and raise."""
    meter, _server = await connected_server()

    with pytest.raises(NotImplementedError):
        await meter.get_rate()
    with pytest.raises(NotImplementedError):
        await meter.set_rate(None)  # type: ignore[arg-type]
    with pytest.raises(NotImplementedError):
        await meter.get_input_impedance()
    with pytest.raises(NotImplementedError):
        await meter.set_input_impedance(None)  # type: ignore[arg-type]


def test_driver_satisfies_the_protocol() -> None:
    """The driver implements the digital multimeter contract."""
    assert isinstance(UT8806E(FakeUt8806Server()), DigitalMultimeterProtocol)
