"""Tests for the UT8806E SCPI dialect."""

import pytest

try:
    from src.scietex.hal.dmm.base import MeasurementFunction, RangeSelector
    from src.scietex.hal.dmm.base.errors import ScpiError, UnexpectedResponse
    from src.scietex.hal.dmm.unit.ut8806 import UT8806Dialect
except ImportError:
    from scietex.hal.dmm.base import MeasurementFunction, RangeSelector
    from scietex.hal.dmm.base.errors import ScpiError, UnexpectedResponse
    from scietex.hal.dmm.unit.ut8806 import UT8806Dialect

DIALECT = UT8806Dialect()


def test_encode_appends_a_newline() -> None:
    """A command is ASCII text followed by a single newline."""
    assert DIALECT.encode("FUNC?") == b"FUNC?\n"


def test_identify_and_reset_builders() -> None:
    """The common commands are spelled as the manual documents."""
    assert DIALECT.identify() == "*IDN?"
    assert DIALECT.reset() == "*RST"
    assert DIALECT.clear_status() == "*CLS"
    assert DIALECT.operation_complete() == "*OPC?"


def test_error_query_uses_the_next_form() -> None:
    """The bare SYST:ERR? form wedges the endpoint; only :NEXT replies."""
    assert DIALECT.error_query() == "SYST:ERR:NEXT?"


def test_function_setter_quotes_the_short_spelling() -> None:
    """FUNC takes a quoted short spelling."""
    assert DIALECT.set_function(MeasurementFunction.DCV) == 'FUNC "VOLT:DC"'
    assert DIALECT.set_function(MeasurementFunction.DIODE) == 'FUNC "DIODe"'


def test_function_query() -> None:
    """FUNC? is a bare query."""
    assert DIALECT.function() == "FUNC?"


def test_measure_builders_use_the_short_spelling() -> None:
    """MEAS:<short>? is built for every function."""
    assert DIALECT.measure(MeasurementFunction.DCV) == "MEAS:VOLT:DC?"
    assert DIALECT.measure(MeasurementFunction.CONT) == "MEAS:CONT?"
    assert DIALECT.measure(MeasurementFunction.DIODE) == "MEAS:DIODe?"


def test_range_builders_use_the_short_spelling() -> None:
    """Range commands are <function>:RANG, not :MEAS:<function>."""
    assert DIALECT.range_query(MeasurementFunction.DCV) == "VOLT:DC:RANG?"
    assert DIALECT.range_query(MeasurementFunction.FREQ) == "FREQ:VOLT:RANG?"
    assert DIALECT.range_query(MeasurementFunction.PERIOD) == "PER:VOLT:RANG?"


def test_set_range_formats_a_full_scale_value() -> None:
    """A numeric selector is sent as a full-scale value in scientific notation."""
    assert (
        DIALECT.set_range(MeasurementFunction.DCV, 20.0) == "VOLT:DC:RANG 2.000000E+01"
    )


def test_set_range_accepts_a_sentinel() -> None:
    """MIN/MAX/DEF are sent verbatim."""
    assert (
        DIALECT.set_range(MeasurementFunction.DCV, RangeSelector.MIN)
        == "VOLT:DC:RANG MIN"
    )
    assert (
        DIALECT.set_range(MeasurementFunction.DCV, RangeSelector.MAX)
        == "VOLT:DC:RANG MAX"
    )
    assert (
        DIALECT.set_range(MeasurementFunction.DCV, RangeSelector.DEF)
        == "VOLT:DC:RANG DEF"
    )


def test_auto_range_builders() -> None:
    """Auto-range is a boolean switch on the range command."""
    assert DIALECT.auto_range_query(MeasurementFunction.DCV) == "VOLT:DC:RANG:AUTO?"
    assert (
        DIALECT.set_auto_range(MeasurementFunction.DCV, enabled=True)
        == "VOLT:DC:RANG:AUTO ON"
    )
    assert (
        DIALECT.set_auto_range(MeasurementFunction.DCV, enabled=False)
        == "VOLT:DC:RANG:AUTO OFF"
    )


def test_range_builders_reject_continuity_and_diode() -> None:
    """Continuity and diode accept no range parameter."""
    for function in (MeasurementFunction.CONT, MeasurementFunction.DIODE):
        with pytest.raises(ValueError):
            DIALECT.range_query(function)
        with pytest.raises(ValueError):
            DIALECT.set_range(function, 1.0)
        with pytest.raises(ValueError):
            DIALECT.auto_range_query(function)
        with pytest.raises(ValueError):
            DIALECT.set_auto_range(function, enabled=True)


def test_supports_range() -> None:
    """Every function except continuity and diode accepts a range."""
    assert DIALECT.supports_range(MeasurementFunction.DCV)
    assert not DIALECT.supports_range(MeasurementFunction.CONT)
    assert not DIALECT.supports_range(MeasurementFunction.DIODE)


def test_parse_identity() -> None:
    """The real *IDN? response splits into four fields."""
    identity = DIALECT.parse_identity("UNI-T,UT8806,AHM2624330009,SW V0.01.0085")
    assert identity.vendor == "UNI-T"
    assert identity.model == "UT8806"
    assert identity.serial == "AHM2624330009"
    assert identity.firmware == "SW V0.01.0085"


def test_parse_identity_rejects_a_short_response() -> None:
    """Fewer than four fields is not an identity."""
    with pytest.raises(UnexpectedResponse):
        DIALECT.parse_identity("garbage")


def test_parse_error() -> None:
    """The error queue entry splits into a code and a message."""
    assert DIALECT.parse_error('0,"No error"') is None
    error = DIALECT.parse_error('-113,"Undefined header"')
    assert isinstance(error, ScpiError)
    assert error.code == -113
    assert error.message == "Undefined header"


def test_parse_error_rejects_garbage() -> None:
    """A payload without a code and message is not an error entry."""
    with pytest.raises(UnexpectedResponse):
        DIALECT.parse_error("garbage")


def test_parse_function_accepts_quoted_short_spellings() -> None:
    """FUNC? answers with a quoted short spelling."""
    assert DIALECT.parse_function('"VOLT:DC"') is MeasurementFunction.DCV
    assert DIALECT.parse_function('"CURR:AC"') is MeasurementFunction.ACI
    assert DIALECT.parse_function('"RES"') is MeasurementFunction.RES2W


def test_parse_function_accepts_the_truncated_diode_token() -> None:
    """The device truncates the diode token to DIOD."""
    assert DIALECT.parse_function('"DIOD"') is MeasurementFunction.DIODE
    assert DIALECT.parse_function('"DIODe"') is MeasurementFunction.DIODE


def test_parse_function_rejects_garbage() -> None:
    """An unknown token is not a measurement function."""
    with pytest.raises(UnexpectedResponse):
        DIALECT.parse_function('"NOPE"')


def test_parse_range_value() -> None:
    """The range query answers with a full-scale value."""
    assert DIALECT.parse_range_value("+2.00000000E+01") == 20.0
    assert DIALECT.parse_range_value("+1.00000000E+08") == 100e6


def test_parse_range_value_rejects_non_positive() -> None:
    """A range value must be finite and positive."""
    with pytest.raises(UnexpectedResponse):
        DIALECT.parse_range_value("0")
    with pytest.raises(UnexpectedResponse):
        DIALECT.parse_range_value("garbage")


def test_parse_bool() -> None:
    """The auto-range query answers 0 or 1."""
    assert DIALECT.parse_bool("1") is True
    assert DIALECT.parse_bool("0") is False
    assert DIALECT.parse_bool("ON") is True
    assert DIALECT.parse_bool("OFF") is False


def test_parse_bool_rejects_garbage() -> None:
    """An unknown token is not a boolean."""
    with pytest.raises(UnexpectedResponse):
        DIALECT.parse_bool("maybe")


def test_parse_reading_finite_value() -> None:
    """A finite value is a normal reading."""
    value, overload = DIALECT.parse_reading("+1.04743338E+00")
    assert value == pytest.approx(1.04743338)
    assert overload is False


def test_parse_reading_overload_sentinel() -> None:
    """The 9.9e37 magnitude is an overload and keeps its value."""
    value, overload = DIALECT.parse_reading("+9.90000000E+37")
    assert value == pytest.approx(9.9e37)
    assert overload is True
    value, overload = DIALECT.parse_reading("-9.90000000E+37")
    assert value == pytest.approx(-9.9e37)
    assert overload is True


def test_parse_reading_invalid_marker() -> None:
    """The * marker means no numeric value and an overload."""
    assert DIALECT.parse_reading("*") == (None, True)


def test_parse_reading_rejects_garbage() -> None:
    """A payload that is neither a number nor the marker is rejected."""
    with pytest.raises(UnexpectedResponse):
        DIALECT.parse_reading("garbage")
