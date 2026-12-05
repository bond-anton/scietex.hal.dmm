"""Tests for the UNI-T UT161E frame codec and measurement decoder.

The ``FIXTURES`` table reproduces all 37 payloads of the frozen spec §9. Each
expected dictionary asserts only what that fixture's annotation states, plus the
mode byte itself; the decoder is also covered for displays the annotations do
not exercise.

The three bench captures of §9 are rebuilt from their fourteen payload bytes
with :func:`~scietex.hal.dmm.unit.ut161.frames.checksum`. The spec prints
``03 9a`` for the second capture and ``03 9f`` for the third, but those do not
equal the checksum of the payload bytes listed beside them (``03 99`` and
``03 9a``); the payload bytes are authoritative, so the frames here carry the
recomputed checksum and :func:`parse_frame` verifies it.
"""

import math

import pytest

try:
    from src.scietex.hal.dmm.base import (
        FramingError,
        MeasurementFunction,
        UnexpectedResponse,
    )
    from src.scietex.hal.dmm.unit.ut161.codes import (
        RANGES_BY_MODE,
        function_for_mode,
        range_for_mode,
        unit_for_mode,
    )
    from src.scietex.hal.dmm.unit.ut161.frames import (
        ACK_PAYLOAD,
        MEASUREMENT_LENGTH,
        SYNC,
        build_command,
        checksum,
        is_ack,
        parse_frame,
        parse_measurement,
    )
except ImportError:
    from scietex.hal.dmm.base import (
        FramingError,
        MeasurementFunction,
        UnexpectedResponse,
    )
    from scietex.hal.dmm.unit.ut161.codes import (
        RANGES_BY_MODE,
        function_for_mode,
        range_for_mode,
        unit_for_mode,
    )
    from scietex.hal.dmm.unit.ut161.frames import (
        ACK_PAYLOAD,
        MEASUREMENT_LENGTH,
        SYNC,
        build_command,
        checksum,
        is_ack,
        parse_frame,
        parse_measurement,
    )

FIXTURES = [
    (
        "dcv_negative",
        "02 30 2D 31 2E 35 39 30 36 03 01 30 30 31",
        {
            "mode": 0x02,
            "range_index": 0,
            "value": -1.5906,
            "overload": False,
            "auto_range": True,
        },
    ),
    (
        "dcv_hold_on",
        "02 30 20 30 2E 30 30 30 30 00 00 32 30 31",
        {"mode": 0x02, "value": 0.0, "hold": True, "auto_range": True},
    ),
    (
        "dcv_rel_on",
        "02 30 20 30 2E 30 30 30 30 00 00 31 34 30",
        {"mode": 0x02, "value": 0.0, "rel": True, "auto_range": False},
    ),
    (
        "dcv_minmax_max",
        "02 30 20 30 2E 30 30 30 31 00 00 38 34 30",
        {"mode": 0x02, "value": 0.0001, "min_max": "MAX"},
    ),
    (
        "dcv_manual",
        "02 30 2D 30 2E 30 30 30 30 00 00 30 34 31",
        {"mode": 0x02, "value": -0.0, "auto_range": False},
    ),
    (
        "dcv_range_22V",
        "02 31 2D 20 30 2E 30 30 30 00 00 30 34 30",
        {"mode": 0x02, "range_index": 1, "value": -0.0},
    ),
    (
        "dcv_short",
        "02 30 2D 30 2E 30 30 30 30 00 00 30 30 31",
        {"mode": 0x02, "value": -0.0, "auto_range": True},
    ),
    (
        "acv",
        "00 30 20 30 2E 30 35 31 32 00 00 30 30 30",
        {"mode": 0x00, "range_index": 0, "value": 0.0512, "overload": False},
    ),
    (
        "acv_range_1000V",
        "00 33 20 20 20 20 30 2E 30 00 00 30 34 30",
        {"mode": 0x00, "range_index": 3, "value": 0.0},
    ),
    (
        "dcmv",
        "03 30 20 20 31 31 2E 33 36 04 04 30 34 30",
        {"mode": 0x03, "value": 11.36, "unit": "mV"},
    ),
    (
        "dcmv_negative",
        "03 30 2D 31 32 31 2E 34 38 04 04 30 34 31",
        {"mode": 0x03, "value": -121.48, "unit": "mV"},
    ),
    (
        "acmv",
        "01 30 20 31 31 34 2E 38 38 02 01 30 34 30",
        {"mode": 0x01, "value": 114.88, "unit": "mV"},
    ),
    (
        "ohm_open",
        "06 36 20 20 4F 4C 2E 20 20 04 04 30 30 30",
        {"mode": 0x06, "range_index": 6, "value": None, "overload": True},
    ),
    (
        "ohm_body",
        "06 34 20 31 2E 32 31 35 36 02 04 30 30 30",
        {"mode": 0x06, "range_index": 4, "value": 1.2156},
    ),
    (
        "ohm_short",
        "06 30 20 20 20 30 2E 34 35 00 00 30 30 30",
        {"mode": 0x06, "range_index": 0, "value": 0.45},
    ),
    (
        "continuity",
        "07 30 20 20 20 30 2E 36 30 04 04 30 34 30",
        {"mode": 0x07, "value": 0.6, "function": MeasurementFunction.CONT},
    ),
    (
        "diode",
        "08 30 20 2E 4F 4C 20 20 20 04 04 30 34 30",
        {
            "mode": 0x08,
            "value": None,
            "overload": True,
            "function": MeasurementFunction.DIODE,
        },
    ),
    (
        "capacitance",
        "09 30 20 20 30 2E 30 31 33 04 04 30 30 30",
        {"mode": 0x09, "range_index": 0, "value": 0.013},
    ),
    (
        "hz",
        "04 30 20 20 20 30 2E 30 30 04 04 30 30 30",
        {
            "mode": 0x04,
            "range_index": 0,
            "value": 0.0,
            "function": MeasurementFunction.FREQ,
        },
    ),
    (
        "hz_range_220Hz",
        "04 31 20 20 20 35 30 2E 30 00 04 30 30 30",
        {"mode": 0x04, "range_index": 1, "value": 50.0},
    ),
    (
        "duty",
        "05 30 20 20 20 20 30 2E 30 04 04 30 30 30",
        {"mode": 0x05, "value": 0.0, "unit": "%", "function": None},
    ),
    (
        "duty_50pct",
        "05 30 20 20 20 35 30 2E 31 00 04 30 30 30",
        {"mode": 0x05, "value": 50.1},
    ),
    (
        "ncv",
        "14 30 20 20 20 20 20 2D 20 04 04 30 34 31",
        {
            "mode": 0x14,
            "value": 1.0,
            "unit": "level",
            "function": None,
            "overload": False,
        },
    ),
    (
        "hfe_empty",
        "12 30 20 20 20 20 20 30 20 00 00 30 34 30",
        {"mode": 0x12, "value": 0.0, "function": None},
    ),
    (
        "hfe_overload",
        "12 30 20 20 4F 4C 20 20 20 04 04 30 34 30",
        {"mode": 0x12, "value": None, "overload": True},
    ),
    (
        "lpfv",
        "18 33 20 20 20 38 31 2E 31 00 00 30 35 30",
        {"mode": 0x18, "range_index": 3, "value": 81.1, "high_voltage": True},
    ),
    (
        "acdcv_cell_dc",
        "19 30 20 30 2E 30 30 31 34 00 01 30 30 30",
        {"mode": 0x19, "value": 0.0014, "ac": False},
    ),
    (
        "acdcv_cell_ac",
        "19 30 20 30 2E 30 36 31 30 00 01 30 30 38",
        {"mode": 0x19, "value": 0.061, "ac": True},
    ),
    (
        "dca",
        "10 31 20 20 30 2E 30 30 30 00 00 30 34 30",
        {"mode": 0x10, "range_index": 1, "value": 0.0},
    ),
    (
        "aca",
        "11 31 20 20 30 2E 33 30 34 00 00 30 34 30",
        {"mode": 0x11, "range_index": 1, "value": 0.304},
    ),
    (
        "dcma",
        "0E 30 20 20 30 2E 30 30 30 00 00 30 30 31",
        {"mode": 0x0E, "value": 0.0, "unit": "mA"},
    ),
    (
        "acma",
        "0F 30 20 20 30 2E 33 33 39 00 00 30 30 30",
        {"mode": 0x0F, "value": 0.339, "unit": "mA"},
    ),
    (
        "dcua",
        "0C 30 20 20 20 30 2E 30 30 00 00 30 30 30",
        {"mode": 0x0C, "value": 0.0, "unit": "µA"},
    ),
    (
        "acua",
        "0D 30 20 20 20 33 2E 35 31 00 00 30 30 30",
        {"mode": 0x0D, "value": 3.51, "unit": "µA"},
    ),
    (
        "aca_peak_p-max",
        "11 31 20 20 30 2E 31 39 38 00 00 30 34 34",
        {"mode": 0x11, "value": 0.198, "peak": "P-MAX"},
    ),
    (
        "acma_peak_p-max",
        "0F 30 20 20 30 2E 33 35 38 00 00 30 34 34",
        {"mode": 0x0F, "value": 0.358, "peak": "P-MAX"},
    ),
    (
        "acua_peak_p-max",
        "0D 30 20 20 20 31 2E 38 39 00 00 30 34 34",
        {"mode": 0x0D, "value": 1.89, "peak": "P-MAX"},
    ),
]

BENCH_CAPTURES = [
    (
        "capture_auto_positive",
        "02 30 20 30 2E 30 30 30 36 00 00 30 30 31",
        {"mode": 0x02, "range_index": 0, "value": 0.0006, "auto_range": True},
    ),
    (
        "capture_auto_negative",
        "02 30 2D 30 2E 30 31 33 30 00 00 30 30 30",
        {"mode": 0x02, "range_index": 0, "value": -0.013, "auto_range": True},
    ),
    (
        "capture_manual_negative_zero",
        "02 30 2D 30 2E 30 30 30 30 00 00 30 34 31",
        {
            "mode": 0x02,
            "range_index": 0,
            "value": -0.0,
            "auto_range": False,
            "high_voltage": False,
        },
    ),
]


def _payload(text: str) -> bytes:
    """Return the fourteen payload bytes of a space-separated hex string."""
    return bytes.fromhex(text)


def _frame(payload: bytes) -> bytes:
    """Wrap a payload in a frame with the correct length byte and checksum."""
    body = SYNC + bytes([MEASUREMENT_LENGTH]) + payload
    return body + checksum(body)


@pytest.mark.parametrize(
    ("name", "payload_hex", "expected"), FIXTURES, ids=[f[0] for f in FIXTURES]
)
def test_fixture_decodes(name, payload_hex, expected) -> None:
    """Each frozen fixture decodes to the fields its annotation states."""
    payload = _payload(payload_hex)
    assert len(payload) == 14
    measurement = parse_measurement(payload)
    assert len(measurement.display) == 7
    for field, value in expected.items():
        assert getattr(measurement, field) == value, f"{name}.{field}"


@pytest.mark.parametrize(
    ("name", "payload_hex", "expected"), FIXTURES, ids=[f[0] for f in FIXTURES]
)
def test_fixture_frame_round_trips(name, payload_hex, expected) -> None:
    """A frame built around a fixture payload parses back to that payload."""
    payload = _payload(payload_hex)
    assert parse_frame(_frame(payload)) == payload


@pytest.mark.parametrize(
    ("name", "payload_hex", "expected"),
    BENCH_CAPTURES,
    ids=[capture[0] for capture in BENCH_CAPTURES],
)
def test_bench_capture(name, payload_hex, expected) -> None:
    """The three bench captures parse and decode to their annotations."""
    payload = _payload(payload_hex)
    raw = _frame(payload)
    assert parse_frame(raw) == payload
    measurement = parse_measurement(payload)
    for field, value in expected.items():
        assert getattr(measurement, field) == value, f"{name}.{field}"


def test_negative_zero_keeps_its_sign() -> None:
    """``-0`` is a real reading and keeps the sign bit."""
    payloads = {name: payload for name, payload, _ in FIXTURES + BENCH_CAPTURES}
    for name in ("dcv_manual", "dcv_short", "capture_manual_negative_zero"):
        value = parse_measurement(_payload(payloads[name])).value
        assert value is not None
        assert math.copysign(1.0, value) == -1.0


def test_checksum_is_a_big_endian_word_sum() -> None:
    """The checksum covers the sync, length and payload bytes."""
    assert checksum(b"\xab\xcd\x03\x5e") == b"\x01\xd9"
    assert checksum(b"\xab\xcd\x03\x5f") == b"\x01\xda"
    assert checksum(b"\xab\xcd\x03\x4a") == b"\x01\xc5"


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        (0x5E, "ab cd 03 5e 01 d9"),
        (0x5F, "ab cd 03 5f 01 da"),
        (0x4A, "ab cd 03 4a 01 c5"),
    ],
)
def test_build_command(command, expected) -> None:
    """Command frames carry the documented checksum."""
    assert build_command(command) == bytes.fromhex(expected)


@pytest.mark.parametrize("command", [-1, 0x100, 1000])
def test_build_command_rejects_out_of_range(command) -> None:
    """A command byte must fit in one byte."""
    with pytest.raises(ValueError):
        build_command(command)


def test_parse_ack() -> None:
    """The acknowledgement frame parses and is recognised as one."""
    body = SYNC + b"\x04" + ACK_PAYLOAD
    payload = parse_frame(body + checksum(body))
    assert payload == ACK_PAYLOAD
    assert is_ack(payload)


def test_checksum_mismatch_is_unexpected() -> None:
    """A wrong checksum means the bytes are not the expected reply."""
    raw = bytearray(_frame(_payload(FIXTURES[0][1])))
    raw[-1] ^= 0xFF
    with pytest.raises(UnexpectedResponse):
        parse_frame(bytes(raw))


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda raw: raw[:-1], id="truncated"),
        pytest.param(lambda raw: raw[:2], id="short"),
        pytest.param(lambda raw: b"\x00\x00" + raw[2:], id="bad-sync"),
    ],
)
def test_structurally_invalid_frame_is_framing_error(mutate) -> None:
    """A truncated frame or a bad sync is a framing error, not a response."""
    raw = _frame(_payload(FIXTURES[0][1]))
    with pytest.raises(FramingError):
        parse_frame(mutate(raw))


@pytest.mark.parametrize("length", [13, 15])
def test_parse_measurement_rejects_wrong_length(length) -> None:
    """The measurement payload is exactly fourteen bytes."""
    with pytest.raises(ValueError):
        parse_measurement(bytes(length))


def test_all_dashes_yield_no_reading() -> None:
    """An all-dash display says the meter has no reading, not zero."""
    payload = bytes.fromhex("02 30 20 20 2D 2D 2D 2D 20 00 00 30 30 30")
    measurement = parse_measurement(payload)
    assert measurement.value is None
    assert measurement.overload is None


def test_unrecognised_display_yields_unknown() -> None:
    """Text that is neither a number nor OL becomes unknown, never a number."""
    payload = bytes.fromhex("02 30 41 42 43 20 20 20 20 00 00 30 30 30")
    measurement = parse_measurement(payload)
    assert measurement.value is None
    assert measurement.overload is None


def test_ncv_ef_is_level_zero() -> None:
    """The NCV ``EF`` display is proximity level zero."""
    payload = bytes.fromhex("14 30 20 20 45 46 20 20 20 04 04 30 34 31")
    measurement = parse_measurement(payload)
    assert measurement.value == 0.0
    assert measurement.overload is False


def test_ncv_dashes_count_the_level() -> None:
    """The NCV dash display reports one level per dash."""
    payload = bytes.fromhex("14 30 20 2D 20 2D 20 2D 20 04 04 30 34 31")
    measurement = parse_measurement(payload)
    assert measurement.value == 3.0


def test_unknown_mode_does_not_raise() -> None:
    """A mode byte the tables do not know decodes without a function or unit."""
    payload = bytes.fromhex("7F 30 20 20 20 31 2E 30 20 00 00 30 30 30")
    measurement = parse_measurement(payload)
    assert measurement.mode == 0x7F
    assert measurement.function is None
    assert measurement.unit is None
    assert measurement.value == 1.0
    assert function_for_mode(0x7F) is None
    assert unit_for_mode(0x7F) is None
    assert range_for_mode(0x7F, 0) is None


def test_range_table_is_looked_up_by_mode_and_index() -> None:
    """A decoded range index resolves against the mode's table."""
    assert range_for_mode(0x02, 0) == RANGES_BY_MODE[0x02][0]
    assert range_for_mode(0x02, 0).full_scale == 2.2
    assert range_for_mode(0x10, 0) is None
