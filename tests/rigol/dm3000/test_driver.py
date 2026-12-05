"""Tests for the generic DM3000 driver and its DM3058E binding."""

from dataclasses import replace

import pytest

try:
    from src.scietex.hal.dmm.base import (
        Access,
        CommandSet,
        DigitalMultimeterProtocol,
        InputImpedance,
        MeasurementFunction,
        RangeSelector,
        Rate,
        ScpiError,
    )
    from src.scietex.hal.dmm.rigol.dm3000 import (
        DM3000,
        DM3058E,
        DM3058E_CAPABILITIES,
    )
except ImportError:
    from scietex.hal.dmm.base import (
        Access,
        CommandSet,
        DigitalMultimeterProtocol,
        InputImpedance,
        MeasurementFunction,
        RangeSelector,
        Rate,
        ScpiError,
    )
    from scietex.hal.dmm.rigol.dm3000 import (
        DM3000,
        DM3058E,
        DM3058E_CAPABILITIES,
    )

from fakes import FakeDmmServer, FakeTransport

NO_ERROR = '0,"No error"'

MEASUREMENTS = [
    (MeasurementFunction.DCV, "V", ":MEAS:VOLT:DC?"),
    (MeasurementFunction.ACV, "V", ":MEAS:VOLT:AC?"),
    (MeasurementFunction.DCI, "A", ":MEAS:CURR:DC?"),
    (MeasurementFunction.ACI, "A", ":MEAS:CURR:AC?"),
    (MeasurementFunction.RES2W, "OHM", ":MEAS:RES?"),
    (MeasurementFunction.RES4W, "OHM", ":MEAS:FRES?"),
    (MeasurementFunction.FREQ, "HZ", ":MEAS:FREQuency?"),
    (MeasurementFunction.PERIOD, "S", ":MEAS:PERiod?"),
    (MeasurementFunction.CAP, "F", ":MEAS:CAPacitance?"),
    (MeasurementFunction.CONT, "OHM", ":MEAS:CONTinuity?"),
    (MeasurementFunction.DIODE, "V", ":MEAS:DIODe?"),
]


class _ImpedanceReadableDmm(DM3058E):
    """A test-only model that grants the impedance read-back the DM3058E lacks."""

    capabilities = replace(
        DM3058E_CAPABILITIES,
        input_impedance=replace(
            DM3058E_CAPABILITIES.input_impedance,
            access=Access(read=True, write=True),
        ),
    )


async def connected_server(**kwargs) -> tuple[DM3058E, FakeDmmServer]:
    """Return a connected DM3058E and the server it talks to."""
    server = FakeDmmServer(**kwargs)
    meter = DM3058E(server)
    assert await meter.connect() is True
    return meter, server


@pytest.mark.asyncio
async def test_connect_forces_the_rigol_command_set() -> None:
    """A device left in AGILENT is switched to RIGOL before anything else."""
    server = FakeDmmServer(command_set="AGILENT")
    meter = DM3058E(server)

    assert await meter.connect() is True
    assert server.written_texts == ["CMDSET RIGOL", "*CLS"]
    assert server.queried_texts == ["*IDN?"]
    assert server.command_set == "RIGOL"


@pytest.mark.asyncio
async def test_connect_reports_a_foreign_model() -> None:
    """A device that answers as another model is not this driver's meter."""
    transport = FakeTransport({"*IDN?": "Keysight Technologies,34461A,MY123,1.0"})
    meter = DM3058E(transport)

    assert await meter.connect() is False


@pytest.mark.asyncio
async def test_connect_reports_an_unverifiable_identity() -> None:
    """An identity that does not split into four fields cannot be verified."""
    transport = FakeTransport({"*IDN?": "garbage"})
    meter = DM3058E(transport)

    assert await meter.connect() is None


@pytest.mark.asyncio
async def test_identify_reuses_the_connected_identity() -> None:
    """The identity parsed during connect is not queried a second time."""
    meter, server = await connected_server()

    identity = await meter.identify()

    assert identity.model == "DM3058E"
    assert identity.serial == "DM3R254503429"
    assert server.queried_texts.count("*IDN?") == 1


@pytest.mark.asyncio
async def test_get_function_reads_the_short_token() -> None:
    """``:FUNC?`` answers ``4WR``, which maps back to four-wire resistance."""
    meter, _server = await connected_server(function=MeasurementFunction.RES4W)

    assert await meter.get_function() is MeasurementFunction.RES4W


@pytest.mark.asyncio
async def test_set_function_writes_and_drains() -> None:
    """A function selection is followed by one error-queue drain."""
    transport = FakeTransport({"SYST:ERR?": NO_ERROR})
    meter = DM3058E(transport)

    await meter.set_function(MeasurementFunction.CONT)

    assert transport.written_texts == [":FUNC:CONTinuity"]
    assert transport.queried_texts == ["SYST:ERR?"]


@pytest.mark.asyncio
async def test_get_range_returns_the_device_index() -> None:
    """The bare index digit parses into an integer."""
    transport = FakeTransport({":MEAS:VOLT:DC:RANGe?": "3"})
    meter = DM3058E(transport)

    assert await meter.get_range(MeasurementFunction.DCV) == 3


@pytest.mark.asyncio
async def test_get_range_resolves_the_current_function() -> None:
    """A ``None`` function is resolved with one ``:FUNC?`` query."""
    meter, server = await connected_server(function=MeasurementFunction.RES4W)

    assert await meter.get_range() == 0
    assert server.queried_texts[-2:] == [":FUNC?", ":MEAS:FRES:RANGe?"]


@pytest.mark.asyncio
async def test_set_range_switches_to_manual_ranging_first() -> None:
    """Range selection sends ``:MEAS MANU`` before the range command."""
    transport = FakeTransport({"SYST:ERR?": NO_ERROR})
    meter = DM3058E(transport)

    await meter.set_range(3, MeasurementFunction.DCV)

    assert transport.written_texts == [":MEAS MANU", ":MEAS:VOLT:DC 3"]
    assert transport.queried_texts == ["SYST:ERR?"]


@pytest.mark.parametrize(
    "selector", [RangeSelector.MIN, RangeSelector.MAX, RangeSelector.DEF]
)
@pytest.mark.asyncio
async def test_set_range_passes_a_sentinel_through(selector) -> None:
    """The auto-selection sentinels are forwarded verbatim."""
    transport = FakeTransport({"SYST:ERR?": NO_ERROR})
    meter = DM3058E(transport)

    await meter.set_range(selector, MeasurementFunction.DCV)

    assert transport.written_texts == [":MEAS MANU", f":MEAS:VOLT:DC {selector.value}"]


@pytest.mark.asyncio
async def test_set_range_rejects_an_out_of_table_index_without_writing() -> None:
    """ACI has four ranges; index four fails before any command is sent."""
    transport = FakeTransport({"SYST:ERR?": NO_ERROR})
    meter = DM3058E(transport)

    with pytest.raises(ValueError, match="range index 4"):
        await meter.set_range(4, MeasurementFunction.ACI)

    assert transport.writes == []
    assert transport.queries == []


@pytest.mark.asyncio
async def test_set_auto_range_writes_the_mode() -> None:
    """Both auto-range directions reach the device, which tracks the mode."""
    meter, server = await connected_server()
    server.manual = True

    await meter.set_auto_range(True)

    assert server.manual is False

    await meter.set_auto_range(False)

    assert server.manual is True
    assert server.written_texts[2:] == [":MEAS AUTO", ":MEAS MANU"]
    assert server.queried_texts.count("SYST:ERR?") == 2


@pytest.mark.asyncio
async def test_get_rate_reads_the_full_word() -> None:
    """``:RATE:?`` answers ``SLOW``, not ``S``."""
    transport = FakeTransport({":RATE:VOLT:DC?": "SLOW"})
    meter = DM3058E(transport)

    assert await meter.get_rate(MeasurementFunction.DCV) is Rate.SLOW


@pytest.mark.asyncio
async def test_get_rate_resolves_the_current_function() -> None:
    """A ``None`` function is resolved before the rate query is built."""
    meter, server = await connected_server(function=MeasurementFunction.ACI)

    assert await meter.get_rate() is Rate.MEDIUM
    assert server.queried_texts[-2:] == [":FUNC?", ":RATE:CURR:AC?"]


@pytest.mark.asyncio
async def test_set_rate_writes_and_drains() -> None:
    """The rate letter is written after the function parameter."""
    transport = FakeTransport({"SYST:ERR?": NO_ERROR})
    meter = DM3058E(transport)

    await meter.set_rate(Rate.FAST, MeasurementFunction.DCV)

    assert transport.written_texts == [":RATE:VOLT:DC F"]
    assert transport.queried_texts == ["SYST:ERR?"]


@pytest.mark.asyncio
async def test_set_rate_rejects_a_function_without_a_rate() -> None:
    """A function without a rate fails before anything is written."""
    transport = FakeTransport({"SYST:ERR?": NO_ERROR})
    meter = DM3058E(transport)

    with pytest.raises(ValueError, match="no integration rate"):
        await meter.set_rate(Rate.FAST, MeasurementFunction.CAP)

    assert transport.writes == []


@pytest.mark.asyncio
async def test_get_input_impedance_is_unreadable_on_the_dm3058e() -> None:
    """The model advertises writing only, so reading raises."""
    meter = DM3058E(FakeTransport())

    with pytest.raises(NotImplementedError, match="input_impedance"):
        await meter.get_input_impedance()


@pytest.mark.asyncio
async def test_set_input_impedance_writes_and_drains() -> None:
    """The impedance selection is followed by a drain."""
    transport = FakeTransport({"SYST:ERR?": NO_ERROR})
    meter = DM3058E(transport)

    await meter.set_input_impedance(InputImpedance.GIG10)

    assert transport.written_texts == [":MEAS:VOLT:DC:IMPedance 10G"]
    assert transport.queried_texts == ["SYST:ERR?"]


@pytest.mark.parametrize(
    ("method_name", "args", "capability"),
    [
        ("get_function", (), "measurement.functions"),
        ("set_function", (MeasurementFunction.DCV,), "measurement.functions"),
        ("get_range", (), "measurement.ranges"),
        ("set_range", (0,), "measurement.ranges"),
        ("set_auto_range", (True,), "measurement.auto_range"),
        ("get_rate", (), "measurement.rate"),
        ("set_rate", (Rate.FAST,), "measurement.rate"),
        ("get_input_impedance", (), "input_impedance"),
        ("set_input_impedance", (InputImpedance.MEG10,), "input_impedance"),
        ("identify", (), "identity"),
        ("read_errors", (), "error_queue"),
    ],
)
@pytest.mark.asyncio
async def test_base_driver_gates_every_optional_accessor(
    method_name, args, capability
) -> None:
    """The generic driver advertises nothing, so each accessor is refused."""
    transport = FakeTransport()
    meter = DM3000(transport)

    with pytest.raises(NotImplementedError, match=capability):
        await getattr(meter, method_name)(*args)

    assert transport.writes == []
    assert transport.queries == []


@pytest.mark.parametrize(
    "property_name",
    [
        "supports_auto_range",
        "supports_input_impedance",
        "can_set_range",
        "can_set_rate",
    ],
)
def test_dm3058e_advertises_its_controls(property_name) -> None:
    """Every optional control is advertised by the model."""
    assert getattr(DM3058E(FakeTransport()), property_name) is True


@pytest.mark.parametrize(
    "property_name",
    [
        "supports_auto_range",
        "supports_input_impedance",
        "can_set_range",
        "can_set_rate",
    ],
)
def test_base_driver_advertises_no_controls(property_name) -> None:
    """The generic driver exposes no optional control."""
    assert getattr(DM3000(FakeTransport()), property_name) is False


def test_driver_satisfies_the_protocol() -> None:
    """The concrete driver implements the whole contract."""
    assert isinstance(DM3058E(FakeTransport()), DigitalMultimeterProtocol)


@pytest.mark.parametrize(("function", "unit", "command"), MEASUREMENTS)
@pytest.mark.asyncio
async def test_measure_reports_the_function_unit(function, unit, command) -> None:
    """Each function reports its own unit and echoes the function."""
    transport = FakeTransport({command: "1.000000E+00", "SYST:ERR?": NO_ERROR})
    meter = DM3058E(transport)

    reading = await meter.measure(function)

    assert reading.value == 1.0
    assert reading.unit == unit
    assert reading.function is function
    assert reading.overload is False


@pytest.mark.asyncio
async def test_measure_flags_the_overload_sentinel() -> None:
    """The verified 9.000000E+15 sentinel means overload, value kept."""
    transport = FakeTransport({":MEAS:VOLT:DC?": "9.000000E+15", "SYST:ERR?": NO_ERROR})
    meter = DM3058E(transport)

    reading = await meter.measure(MeasurementFunction.DCV)

    assert reading.value == 9.0e15
    assert reading.overload is True
    assert reading.raw == "9.000000E+15"


@pytest.mark.asyncio
async def test_measure_below_the_threshold_is_not_an_overload() -> None:
    """A large but finite value under 9.0e15 is a reading."""
    transport = FakeTransport({":MEAS:VOLT:DC?": "8.999999E+15", "SYST:ERR?": NO_ERROR})
    meter = DM3058E(transport)

    reading = await meter.measure(MeasurementFunction.DCV)

    assert reading.overload is False


@pytest.mark.asyncio
async def test_measure_resolves_the_current_function_without_setting_it() -> None:
    """A ``None`` function is queried, not selected, before measuring."""
    meter, server = await connected_server(
        function=MeasurementFunction.RES2W,
        values={MeasurementFunction.RES2W: "1.234000E+02"},
    )

    reading = await meter.measure()

    assert reading.function is MeasurementFunction.RES2W
    assert reading.unit == "OHM"
    assert reading.value == pytest.approx(123.4)
    assert server.written_texts == ["CMDSET RIGOL", "*CLS"]
    assert ":MEAS:RES?" in server.queried_texts


@pytest.mark.asyncio
async def test_measure_does_not_drain_the_error_queue() -> None:
    """A measurement query is never followed by ``SYST:ERR?``."""
    meter, server = await connected_server()

    await meter.measure()

    assert "SYST:ERR?" not in server.queried_texts


@pytest.mark.asyncio
async def test_read_data_reports_the_queryable_state() -> None:
    """The snapshot carries function, range, rate, dialect and trigger."""
    meter, _server = await connected_server(function=MeasurementFunction.DCV)
    await meter.set_rate(Rate.SLOW)

    state = await meter.read_data()

    assert state.function is MeasurementFunction.DCV
    assert state.range_index == 0
    assert state.auto_range is None
    assert state.rate is Rate.SLOW
    assert state.input_impedance is None
    assert state.command_set is CommandSet.RIGOL
    assert state.trigger_source == "AUTO"


@pytest.mark.asyncio
async def test_read_data_leaves_unranged_fields_none() -> None:
    """Continuity has no range table and no rate, so both stay ``None``."""
    meter, _server = await connected_server(function=MeasurementFunction.CONT)

    state = await meter.read_data()

    assert state.function is MeasurementFunction.CONT
    assert state.range_index is None
    assert state.rate is None


@pytest.mark.asyncio
async def test_read_data_never_reports_auto_range() -> None:
    """The device has no auto-range query, so the field stays ``None``."""
    meter, _server = await connected_server()
    await meter.set_auto_range(True)

    state = await meter.read_data()

    assert state.auto_range is None


@pytest.mark.asyncio
async def test_read_data_reports_a_readable_input_impedance() -> None:
    """A model that can read the impedance back reports it in the snapshot."""
    transport = FakeTransport(
        {
            ":MEAS:VOLT:DC:IMPedance?": "10M",
            ":FUNC?": "DCV",
            ":MEAS:VOLT:DC:RANGe?": "2",
            ":RATE:VOLT:DC?": "MEDIUM",
            "CMDSET?": "RIGOL",
            ":TRIG:SOURce?": "AUTO",
        }
    )
    meter = _ImpedanceReadableDmm(transport)

    state = await meter.read_data()

    assert state.input_impedance is InputImpedance.MEG10


@pytest.mark.asyncio
async def test_read_data_drops_an_unexpected_input_impedance() -> None:
    """An impedance answer the driver cannot trust leaves the field ``None``."""
    transport = FakeTransport(
        {
            ":MEAS:VOLT:DC:IMPedance?": "1G",
            ":FUNC?": "DCV",
            ":MEAS:VOLT:DC:RANGe?": "0",
            ":RATE:VOLT:DC?": "MEDIUM",
            "CMDSET?": "RIGOL",
            ":TRIG:SOURce?": "AUTO",
        }
    )
    meter = _ImpedanceReadableDmm(transport)

    state = await meter.read_data()

    assert state.input_impedance is None


@pytest.mark.asyncio
async def test_error_queue_raises_after_a_rejected_configuration() -> None:
    """A non-zero device error surfaces as ``ScpiError`` with its command."""
    transport = FakeTransport(
        {"SYST:ERR?": '-113,"Undefined header; keyword cannot be found"'}
    )
    meter = DM3058E(transport)

    with pytest.raises(ScpiError) as excinfo:
        await meter.set_function(MeasurementFunction.CAP)

    assert excinfo.value.code == -113
    assert excinfo.value.command == ":FUNC:CAPacitance"
    assert "Undefined header" in str(excinfo.value)


@pytest.mark.asyncio
async def test_drain_empties_the_queue_before_raising() -> None:
    """Every queued entry is consumed; the first one is the raised error."""
    meter, server = await connected_server()
    server.errors.append((-113, "Undefined header; keyword cannot be found"))
    server.errors.append((-410, "Query INTERRUPTED"))

    with pytest.raises(ScpiError) as excinfo:
        await meter.set_function(MeasurementFunction.DCV)

    assert excinfo.value.code == -113
    assert list(server.errors) == []


@pytest.mark.asyncio
async def test_read_errors_returns_the_pending_entries() -> None:
    """The error queue is drained in report order and then reads empty."""
    meter, server = await connected_server()
    server.errors.append((-113, "Undefined header; keyword cannot be found"))
    server.errors.append((-410, "Query INTERRUPTED"))

    errors = await meter.read_errors()

    assert [error.code for error in errors] == [-113, -410]
    assert await meter.read_errors() == ()


@pytest.mark.asyncio
async def test_reset_writes_the_reset_sequence() -> None:
    """A reset restores the defaults, clears the status and re-selects RIGOL."""
    transport = FakeTransport()
    meter = DM3058E(transport)

    await meter.reset()

    assert transport.written_texts == ["*RST", "*CLS", "CMDSET RIGOL"]
    assert transport.queries == []


@pytest.mark.asyncio
async def test_recover_resets_the_transport_and_drains() -> None:
    """Recovery resets the byte pipe, clears the status and reads one error."""
    transport = FakeTransport({"SYST:ERR?": NO_ERROR})
    meter = DM3058E(transport)

    await meter.recover()

    assert transport.reset_count == 1
    assert transport.written_texts == ["*CLS"]
    assert transport.queried_texts == ["SYST:ERR?"]


@pytest.mark.asyncio
async def test_close_closes_the_transport() -> None:
    """Closing is forwarded to the transport."""
    transport = FakeTransport()
    meter = DM3058E(transport)

    await meter.close()

    assert transport.close_count == 1
    assert transport.is_open is False
