"""Tests for the RIGOL DM3000 SCPI dialect."""

import pytest

try:
    from src.scietex.hal.dmm.base import (
        CommandSet,
        InputImpedance,
        MeasurementFunction,
        RangeSelector,
        Rate,
        UnexpectedResponse,
    )
    from src.scietex.hal.dmm.rigol.dm3000.dialect import DM3000Dialect
except ImportError:
    from scietex.hal.dmm.base import (
        CommandSet,
        InputImpedance,
        MeasurementFunction,
        RangeSelector,
        Rate,
        UnexpectedResponse,
    )
    from scietex.hal.dmm.rigol.dm3000.dialect import DM3000Dialect

SET_FUNCTIONS = [
    (MeasurementFunction.DCV, ":FUNC:VOLT:DC"),
    (MeasurementFunction.ACV, ":FUNC:VOLT:AC"),
    (MeasurementFunction.DCI, ":FUNC:CURR:DC"),
    (MeasurementFunction.ACI, ":FUNC:CURR:AC"),
    (MeasurementFunction.RES2W, ":FUNC:RES"),
    (MeasurementFunction.RES4W, ":FUNC:FRES"),
    (MeasurementFunction.FREQ, ":FUNC:FREQuency"),
    (MeasurementFunction.PERIOD, ":FUNC:PERiod"),
    (MeasurementFunction.CAP, ":FUNC:CAPacitance"),
    (MeasurementFunction.CONT, ":FUNC:CONTinuity"),
    (MeasurementFunction.DIODE, ":FUNC:DIODe"),
]

MEASURE_QUERIES = [
    (MeasurementFunction.DCV, ":MEAS:VOLT:DC?"),
    (MeasurementFunction.ACV, ":MEAS:VOLT:AC?"),
    (MeasurementFunction.DCI, ":MEAS:CURR:DC?"),
    (MeasurementFunction.ACI, ":MEAS:CURR:AC?"),
    (MeasurementFunction.RES2W, ":MEAS:RES?"),
    (MeasurementFunction.RES4W, ":MEAS:FRES?"),
    (MeasurementFunction.FREQ, ":MEAS:FREQuency?"),
    (MeasurementFunction.PERIOD, ":MEAS:PERiod?"),
    (MeasurementFunction.CAP, ":MEAS:CAPacitance?"),
    (MeasurementFunction.CONT, ":MEAS:CONTinuity?"),
    (MeasurementFunction.DIODE, ":MEAS:DIODe?"),
]

FUNCTION_RESPONSES = [
    (MeasurementFunction.DCV, "DCV"),
    (MeasurementFunction.ACV, "ACV"),
    (MeasurementFunction.DCI, "DCI"),
    (MeasurementFunction.ACI, "ACI"),
    (MeasurementFunction.RES2W, "2WR"),
    (MeasurementFunction.RES4W, "4WR"),
    (MeasurementFunction.FREQ, "FREQ"),
    (MeasurementFunction.PERIOD, "PERI"),
    (MeasurementFunction.CAP, "CAP"),
    (MeasurementFunction.CONT, "CONT"),
    (MeasurementFunction.DIODE, "DIODE"),
]

RATE_QUERIES = [
    (MeasurementFunction.DCV, ":RATE:VOLT:DC?"),
    (MeasurementFunction.ACV, ":RATE:VOLT:AC?"),
    (MeasurementFunction.DCI, ":RATE:CURR:DC?"),
    (MeasurementFunction.ACI, ":RATE:CURR:AC?"),
    (MeasurementFunction.RES2W, ":RATE:RES?"),
    (MeasurementFunction.RES4W, ":RATE:FRES?"),
]


@pytest.fixture
def dialect() -> DM3000Dialect:
    """Return the stateless dialect under test."""
    return DM3000Dialect()


def test_encode_appends_the_terminator(dialect) -> None:
    """A header is encoded as ASCII text plus a single newline."""
    assert dialect.encode(":FUNC?") == b":FUNC?\n"
    assert dialect.encode("CMDSET RIGOL") == b"CMDSET RIGOL\n"


@pytest.mark.parametrize(
    ("method_name", "expected"),
    [
        ("identify", "*IDN?"),
        ("reset", "*RST"),
        ("clear_status", "*CLS"),
        ("operation_complete", "*OPC?"),
        ("error_query", "SYST:ERR?"),
        ("command_set", "CMDSET?"),
        ("function", ":FUNC?"),
        ("input_impedance_query", ":MEAS:VOLT:DC:IMPedance?"),
        ("trigger_source", ":TRIG:SOURce?"),
    ],
)
def test_simple_builders(dialect, method_name, expected) -> None:
    """Every parameterless builder returns its golden header."""
    assert getattr(dialect, method_name)() == expected


@pytest.mark.parametrize("command_set", list(CommandSet))
def test_set_command_set(dialect, command_set) -> None:
    """The command set is written as the documented dialect name."""
    assert dialect.set_command_set(command_set) == f"CMDSET {command_set.value}"


@pytest.mark.parametrize(("function", "expected"), SET_FUNCTIONS)
def test_set_function_uses_the_long_parameter(dialect, function, expected) -> None:
    """The setter takes the long form, not the ``:FUNC?`` token."""
    assert dialect.set_function(function) == expected


@pytest.mark.parametrize(("function", "expected"), MEASURE_QUERIES)
def test_measure_query_uses_the_long_parameter(dialect, function, expected) -> None:
    """A measurement query always names the function; ``:MEAS?`` is a flag."""
    assert dialect.measure(function) == expected


@pytest.mark.parametrize(
    ("function", "expected"),
    [
        (MeasurementFunction.DCV, ":MEAS:VOLT:DC:RANGe?"),
        (MeasurementFunction.RES2W, ":MEAS:RES:RANGe?"),
        (MeasurementFunction.FREQ, ":MEAS:FREQuency:RANGe?"),
    ],
)
def test_range_query(dialect, function, expected) -> None:
    """The range query reuses the long parameter form."""
    assert dialect.range_query(function) == expected


@pytest.mark.parametrize(
    ("selector", "expected"),
    [
        (0, ":MEAS:VOLT:DC 0"),
        (4, ":MEAS:VOLT:DC 4"),
        (RangeSelector.MIN, ":MEAS:VOLT:DC MIN"),
        (RangeSelector.MAX, ":MEAS:VOLT:DC MAX"),
        (RangeSelector.DEF, ":MEAS:VOLT:DC DEF"),
    ],
)
def test_set_range(dialect, selector, expected) -> None:
    """A numeric index and a sentinel take the same parameter slot."""
    assert dialect.set_range(MeasurementFunction.DCV, selector) == expected


def test_set_measure_mode(dialect) -> None:
    """Auto and manual ranging are two distinct commands."""
    assert dialect.set_measure_mode(auto=True) == ":MEAS AUTO"
    assert dialect.set_measure_mode(auto=False) == ":MEAS MANU"


@pytest.mark.parametrize(("function", "expected"), RATE_QUERIES)
def test_rate_query_uses_the_short_function_form(dialect, function, expected) -> None:
    """The rate command drops the ``:DC``/``:AC`` suffix only where documented."""
    assert dialect.rate_query(function) == expected


@pytest.mark.parametrize(
    ("function", "rate", "expected"),
    [
        (MeasurementFunction.DCV, Rate.FAST, ":RATE:VOLT:DC F"),
        (MeasurementFunction.ACV, Rate.MEDIUM, ":RATE:VOLT:AC M"),
        (MeasurementFunction.DCI, Rate.SLOW, ":RATE:CURR:DC S"),
        (MeasurementFunction.RES2W, Rate.FAST, ":RATE:RES F"),
        (MeasurementFunction.RES4W, Rate.SLOW, ":RATE:FRES S"),
    ],
)
def test_set_rate(dialect, function, rate, expected) -> None:
    """The rate letter is appended after the parameter."""
    assert dialect.set_rate(function, rate) == expected


@pytest.mark.parametrize(
    "function",
    [
        MeasurementFunction.CAP,
        MeasurementFunction.FREQ,
        MeasurementFunction.PERIOD,
        MeasurementFunction.CONT,
        MeasurementFunction.DIODE,
    ],
)
def test_rate_rejects_functions_without_a_rate(dialect, function) -> None:
    """Only the six DC/AC functions accept a rate; the rest fail before the wire."""
    assert dialect.supports_rate(function) is False
    with pytest.raises(ValueError, match="no integration rate"):
        dialect.rate_query(function)
    with pytest.raises(ValueError, match="no integration rate"):
        dialect.set_rate(function, Rate.FAST)


@pytest.mark.parametrize("function", [item for item, _ in RATE_QUERIES])
def test_supports_rate_on_the_ranged_functions(dialect, function) -> None:
    """Every function with a rate parameter reports support."""
    assert dialect.supports_rate(function) is True


def test_set_input_impedance(dialect) -> None:
    """The impedance setter writes the enum spelling."""
    assert (
        dialect.set_input_impedance(InputImpedance.MEG10)
        == ":MEAS:VOLT:DC:IMPedance 10M"
    )
    assert (
        dialect.set_input_impedance(InputImpedance.GIG10)
        == ":MEAS:VOLT:DC:IMPedance 10G"
    )


def test_parse_identity(dialect) -> None:
    """The verified identity string splits into four stripped fields."""
    identity = dialect.parse_identity(
        "Rigol Technologies,DM3058E,DM3R254503429,01.01.00.02.03.01"
    )

    assert identity.vendor == "Rigol Technologies"
    assert identity.model == "DM3058E"
    assert identity.serial == "DM3R254503429"
    assert identity.firmware == "01.01.00.02.03.01"
    assert identity.raw.endswith("01.01.00.02.03.01")


def test_parse_identity_rejects_a_short_response(dialect) -> None:
    """Three fields cannot identify a device."""
    with pytest.raises(UnexpectedResponse, match="identity"):
        dialect.parse_identity("Rigol Technologies,DM3058E,DM3R254503429")


def test_parse_error_reports_no_error(dialect) -> None:
    """Code zero is the empty-queue entry, not an error."""
    assert dialect.parse_error('0,"No error"') is None


def test_parse_error_extracts_code_and_message(dialect) -> None:
    """A queued error carries its numeric code and unquoted message."""
    error = dialect.parse_error('-113,"Undefined header; keyword cannot be found"')

    assert error is not None
    assert error.code == -113
    assert error.message == "Undefined header; keyword cannot be found"


def test_parse_error_accepts_an_unquoted_message(dialect) -> None:
    """The quotes are stripped only when both are present."""
    error = dialect.parse_error("-410,Query INTERRUPTED")

    assert error is not None
    assert error.code == -410
    assert error.message == "Query INTERRUPTED"


@pytest.mark.parametrize("text", ["", "0", "-113", 'abc,"message"'])
def test_parse_error_rejects_a_malformed_entry(dialect, text) -> None:
    """An entry without a parseable code and message is unexpected."""
    with pytest.raises(UnexpectedResponse, match="error-queue entry"):
        dialect.parse_error(text)


@pytest.mark.parametrize(("function", "token"), FUNCTION_RESPONSES)
def test_parse_function_round_trip(dialect, function, token) -> None:
    """The short ``:FUNC?`` token maps back to its function."""
    assert dialect.parse_function(token) is function


def test_parse_function_is_case_insensitive(dialect) -> None:
    """A lower-case token still names its function."""
    assert dialect.parse_function(" 2wr ") is MeasurementFunction.RES2W


def test_parse_function_rejects_an_unknown_token(dialect) -> None:
    """An unknown token is not a function."""
    with pytest.raises(UnexpectedResponse, match="measurement function"):
        dialect.parse_function("OHMS")


@pytest.mark.parametrize("text", ["0", "3", " 6 "])
def test_parse_index(dialect, text) -> None:
    """A bare non-negative integer is a range index."""
    assert dialect.parse_index(text) == int(text)


@pytest.mark.parametrize("text", ["", "-1", "3.0", "MAX"])
def test_parse_index_rejects_a_non_index(dialect, text) -> None:
    """A negative, fractional or symbolic payload is unexpected."""
    with pytest.raises(UnexpectedResponse, match="range index"):
        dialect.parse_index(text)


def test_parse_float_reads_scientific_notation(dialect) -> None:
    """A measurement is decimal ASCII without a unit."""
    assert dialect.parse_float("-1.469016E-03") == pytest.approx(-1.469016e-3)
    assert dialect.parse_float("9.000000E+15") == 9.0e15


@pytest.mark.parametrize("text", ["", "nan", "inf", "1.2 V"])
def test_parse_float_rejects_a_non_finite_or_symbolic_value(dialect, text) -> None:
    """A non-numeric or non-finite payload is unexpected."""
    with pytest.raises(UnexpectedResponse, match="measurement value"):
        dialect.parse_float(text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("FAST", Rate.FAST),
        ("MEDIUM", Rate.MEDIUM),
        ("SLOW", Rate.SLOW),
        ("F", Rate.FAST),
        ("M", Rate.MEDIUM),
        ("s", Rate.SLOW),
    ],
)
def test_parse_rate(dialect, text, expected) -> None:
    """The full word and the single letter both parse."""
    assert dialect.parse_rate(text) is expected


def test_parse_rate_rejects_an_unknown_word(dialect) -> None:
    """An unknown rate word is unexpected."""
    with pytest.raises(UnexpectedResponse, match="integration rate"):
        dialect.parse_rate("FASTEST")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("10M", InputImpedance.MEG10),
        ("10G", InputImpedance.GIG10),
        (" 10m ", InputImpedance.MEG10),
    ],
)
def test_parse_input_impedance(dialect, text, expected) -> None:
    """The two selectable impedances parse case-insensitively."""
    assert dialect.parse_input_impedance(text) is expected


def test_parse_input_impedance_rejects_an_unknown_value(dialect) -> None:
    """An impedance outside the domain is unexpected."""
    with pytest.raises(UnexpectedResponse, match="input impedance"):
        dialect.parse_input_impedance("1G")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("RIGOL", CommandSet.RIGOL),
        ("agilent", CommandSet.AGILENT),
        ("Fluke", CommandSet.FLUKE),
    ],
)
def test_parse_command_set(dialect, text, expected) -> None:
    """A known dialect name parses case-insensitively."""
    assert dialect.parse_command_set(text) is expected


def test_parse_command_set_rejects_an_unknown_dialect(dialect) -> None:
    """An unknown dialect name is unexpected."""
    with pytest.raises(UnexpectedResponse, match="command set"):
        dialect.parse_command_set("HP")
