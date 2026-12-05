"""Tests for the UNI-T UT161 driver, driven through a binary fake transport.

The fake speaks the meter side of the UT161 frame protocol: it synthesises a
measurement frame from its own state and applies control commands exactly as the
bench unit does. It is not :mod:`tests.fakes`, which answers SCPI text and
cannot represent a binary frame.
"""

import pytest

try:
    from src.scietex.hal.dmm.base import (
        Access,
        DigitalMultimeterProtocol,
        InputImpedance,
        MeasurementFunction,
        RangeSelector,
        Rate,
        TransportClosed,
        UnexpectedResponse,
    )
    from src.scietex.hal.dmm.unit.ut161 import (
        UT161,
        UT161E,
        UT161E_CAPABILITIES,
    )
    from src.scietex.hal.dmm.unit.ut161.codes import AUTO_RANGE_MODES, RANGES_BY_MODE
    from src.scietex.hal.dmm.unit.ut161.driver import _TRACKING_POLLS
    from src.scietex.hal.dmm.unit.ut161.frames import (
        ACK_PAYLOAD,
        MEASUREMENT_LENGTH,
        SYNC,
        checksum,
    )
except ImportError:
    from scietex.hal.dmm.base import (
        Access,
        DigitalMultimeterProtocol,
        InputImpedance,
        MeasurementFunction,
        RangeSelector,
        Rate,
        TransportClosed,
        UnexpectedResponse,
    )
    from scietex.hal.dmm.unit.ut161 import (
        UT161,
        UT161E,
        UT161E_CAPABILITIES,
    )
    from scietex.hal.dmm.unit.ut161.codes import AUTO_RANGE_MODES, RANGES_BY_MODE
    from scietex.hal.dmm.unit.ut161.driver import _TRACKING_POLLS
    from scietex.hal.dmm.unit.ut161.frames import (
        ACK_PAYLOAD,
        MEASUREMENT_LENGTH,
        SYNC,
        checksum,
    )

MEASUREMENT_COMMAND = 0x5E
"""The command byte that asks for one measurement frame."""

NAME_COMMAND = 0x5F
"""The command byte that asks for the model name."""

RANGE_COMMAND = 0x46
"""Lock the current rung, then step one rung per press."""

AUTO_COMMAND = 0x47
"""Return to auto-range."""

HOLD_COMMAND = 0x4A
"""Toggle display hold."""

EXIT_MIN_MAX_COMMAND = 0x42
"""Leave MIN/MAX tracking."""

EXIT_PEAK_COMMAND = 0x4E
"""Leave peak tracking."""

ENTER_MIN_MAX_COMMAND = 0x41
"""Enter MIN/MAX tracking; holds the range manual."""

ENTER_PEAK_COMMAND = 0x4D
"""Enter peak tracking; holds the range manual."""


def _ack_frame() -> bytes:
    """Build the seven-byte acknowledgement frame."""
    body = SYNC + b"\x04" + ACK_PAYLOAD
    return body + checksum(body)


class FakeUt161Transport:
    """
    A binary fake of the UT161 meter over a byte pipe.

    The mutable state mirrors the fields a measurement frame reports. ``name``,
    ``display``, ``ack_queries``, ``stale_frames`` and ``range_lag`` are public
    knobs a test may set after construction; ``ack_queries`` makes that many
    following queries answer the acknowledgement before the real reply,
    ``stale_frames`` answers each query with the next queued frame instead of
    the real reply, and ``range_lag`` delays a ``0x46`` step by that many
    measurement reads to model the meter's settle time. Entering MIN/MAX with
    ``0x41`` or peak with ``0x4D`` holds the range manual; while tracking,
    ``0x47`` is accepted but leaves the range manual, and ``0x42``/``0x4E``
    clear the flag and restore auto-range. A mode whose dialed function has no
    auto-range cannot switch, so ``0x47`` leaves it manual too.

    Args:
        mode: The mode byte a measurement frame reports.
        range_index: The range low nibble a measurement frame reports.
        manual: Whether the manual-range flag is set.
        hold: Whether the HOLD flag is set.
        min_max: Whether the MAX flag is set.
        peak_max: Whether the P-MAX flag is set.
        start_closed: Start with the transport closed instead of open.
    """

    # The frame knobs stay keyword-only constructor parameters so each test can
    # state its full starting state in one call; a config object would not make
    # the fakes easier to read.
    def __init__(  # noqa: PLR0913
        self,
        *,
        mode: int = 0x02,
        range_index: int = 0,
        manual: bool = False,
        hold: bool = False,
        min_max: bool = False,
        peak_max: bool = False,
        start_closed: bool = False,
    ) -> None:
        self.mode = mode
        self.range_index = range_index
        self.manual = manual
        self.hold = hold
        self.min_max = min_max
        self.peak_max = peak_max
        self.name = "UT161E"
        self.display = " 0.0006"
        self.ack_queries = 0
        self.stale_frames: list[bytes] = []
        self.range_lag = 0
        self._pending: list[tuple[int, bool, int]] = []
        self.commands: list[int] = []
        self.queries: list[int] = []
        self.open_count = 0
        self.close_count = 0
        self.reset_count = 0
        self._is_open = not start_closed

    @property
    def is_open(self) -> bool:
        """Whether the fake connection is open."""
        return self._is_open

    async def open(self) -> None:
        """Open the fake connection."""
        self._is_open = True
        self.open_count += 1

    async def close(self) -> None:
        """Close the fake connection."""
        self._is_open = False
        self.close_count += 1

    async def reset(self) -> None:
        """Recycle the fake connection."""
        self._require_open()
        self.reset_count += 1

    async def write(self, frame: bytes) -> None:
        """Apply one control command and log its command byte."""
        self._require_open()
        command = frame[3]
        self.commands.append(command)
        if command == RANGE_COMMAND:
            self._stage_range()
        elif command == AUTO_COMMAND:
            # Tracking modes hold the range manual and ignore the auto command,
            # as does any mode whose dialed function cannot auto-range.
            if not self._tracking() and self._has_auto_range():
                self.manual = False
                self._pending.clear()
        elif command == HOLD_COMMAND:
            self.hold = not self.hold
        elif command == ENTER_MIN_MAX_COMMAND:
            self.min_max = True
            self.manual = True
        elif command == ENTER_PEAK_COMMAND:
            self.peak_max = True
            self.manual = True
        elif command == EXIT_MIN_MAX_COMMAND:
            self.min_max = False
            self.manual = False
        elif command == EXIT_PEAK_COMMAND:
            self.peak_max = False
            self.manual = False

    def _tracking(self) -> bool:
        """Whether a tracking mode holds the range manual."""
        return self.min_max or self.peak_max

    def _has_auto_range(self) -> bool:
        """Whether the mode's dialed function has auto-range."""
        return self.mode in AUTO_RANGE_MODES

    async def query(self, frame: bytes, *, timeout: float | None = None) -> bytes:
        """Answer one query with a synthetic frame."""
        self._require_open()
        command = frame[3]
        self.queries.append(command)
        if self.stale_frames:
            return self.stale_frames.pop(0)
        if self.ack_queries > 0:
            self.ack_queries -= 1
            return _ack_frame()
        if command == MEASUREMENT_COMMAND:
            self._apply_pending()
            return self._measurement_frame()
        if command == NAME_COMMAND:
            return self._name_frame()
        raise UnexpectedResponse(f"fake has no reply for command 0x{command:02X}")

    def _require_open(self) -> None:
        if not self._is_open:
            raise TransportClosed("fake transport is not open")

    def _stage_range(self) -> None:
        """Stage one ``0x46`` press, visible after ``range_lag`` reads."""
        manual, index = (
            self._pending[-1][1:] if self._pending else (self.manual, self.range_index)
        )
        if not manual:
            self._pending.append((self.range_lag, True, index))
            return
        table = RANGES_BY_MODE.get(self.mode, ())
        if not table:
            return
        indices = [item.index for item in table]
        position = next(
            (slot for slot, candidate in enumerate(indices) if candidate == index),
            0,
        )
        target = indices[(position + 1) % len(indices)]
        self._pending.append((self.range_lag, True, target))

    def _apply_pending(self) -> None:
        """Apply one staged press once its lag has elapsed."""
        if not self._pending:
            return
        delay, manual, index = self._pending[0]
        if delay > 0:
            self._pending[0] = (delay - 1, manual, index)
            return
        self._pending.pop(0)
        self.manual = manual
        self.range_index = index

    def _measurement_frame(self) -> bytes:
        if len(self.display) != 7:
            raise ValueError(f"display must be seven characters: {self.display!r}")
        flags1 = 0x30 | (0x02 if self.hold else 0) | (0x08 if self.min_max else 0)
        flags2 = 0x30 | (0x04 if self.manual else 0)
        flags3 = 0x30 | (0x04 if self.peak_max else 0)
        payload = (
            bytes([self.mode, 0x30 | self.range_index])
            + self.display.encode("ascii")
            + bytes([0x00, 0x00, flags1, flags2, flags3])
        )
        body = SYNC + bytes([MEASUREMENT_LENGTH]) + payload
        return body + checksum(body)

    def _name_frame(self) -> bytes:
        payload = self.name.encode("ascii")
        body = SYNC + bytes([len(payload) + 2]) + payload
        return body + checksum(body)


@pytest.mark.asyncio
async def test_connect_returns_true_for_the_matching_model() -> None:
    """The bench model answers ``UT161E`` and connect verifies it."""
    fake = FakeUt161Transport()
    meter = UT161E(fake)

    assert await meter.connect() is True
    assert fake.open_count == 1


@pytest.mark.asyncio
async def test_connect_returns_false_for_another_model() -> None:
    """A meter that answers another name is reported as a mismatch."""
    fake = FakeUt161Transport()
    fake.name = "UT61E"
    meter = UT161E(fake)

    assert await meter.connect() is False


@pytest.mark.asyncio
async def test_connect_skips_a_leading_ack() -> None:
    """A ``0x5F`` reply may arrive as an ack first; the name follows."""
    fake = FakeUt161Transport()
    fake.ack_queries = 1
    meter = UT161E(fake)

    assert await meter.connect() is True
    assert fake.queries == [NAME_COMMAND, NAME_COMMAND]


@pytest.mark.asyncio
async def test_connect_skips_an_ack_then_a_repeated_name() -> None:
    """The bench connect sequence is ack, name, then a late duplicate name."""
    fake = FakeUt161Transport()
    late = fake._name_frame()
    fake.stale_frames = [_ack_frame(), late, late]
    meter = UT161E(fake)

    assert await meter.connect() is True
    assert fake.queries == [NAME_COMMAND, NAME_COMMAND]
    assert fake.stale_frames == [late]


@pytest.mark.asyncio
async def test_identify_reports_the_static_vendor() -> None:
    """The device reports only the model; the vendor is a driver constant."""
    meter = UT161E(FakeUt161Transport())
    await meter.connect()

    identity = await meter.identify()

    assert identity.vendor == "UNI-T"
    assert identity.model == "UT161E"
    assert identity.serial == ""
    assert identity.firmware == ""
    assert identity.raw == "UT161E"


@pytest.mark.asyncio
async def test_identify_reuses_the_name_from_connect() -> None:
    """The name is cached, so identify does not query the meter again."""
    fake = FakeUt161Transport()
    meter = UT161E(fake)
    await meter.connect()

    await meter.identify()

    assert fake.queries.count(NAME_COMMAND) == 1


@pytest.mark.asyncio
async def test_identify_queries_the_name_when_not_connected() -> None:
    """A driver that skipped connect fetches the name on an open transport."""
    fake = FakeUt161Transport(start_closed=True)
    meter = UT161E(fake)
    await fake.open()

    identity = await meter.identify()

    assert identity.model == "UT161E"
    assert fake.queries == [NAME_COMMAND]


@pytest.mark.asyncio
async def test_identify_requires_an_open_transport() -> None:
    """Identify never opens the transport, so a closed pipe raises."""
    fake = FakeUt161Transport(start_closed=True)
    meter = UT161E(fake)

    with pytest.raises(TransportClosed):
        await meter.identify()

    assert fake.queries == []


@pytest.mark.asyncio
async def test_read_data_maps_the_measurement_frame() -> None:
    """One frame supplies the function, range and auto-range flag."""
    meter = UT161E(FakeUt161Transport(mode=0x02, range_index=1, manual=True))

    state = await meter.read_data()

    assert state.function is MeasurementFunction.DCV
    assert state.range_index == 1
    assert state.auto_range is False
    assert state.rate is None
    assert state.input_impedance is None
    assert state.command_set is None
    assert state.trigger_source is None


@pytest.mark.asyncio
async def test_read_data_reports_auto_range_from_the_manual_flag() -> None:
    """An auto-range meter reports auto when the manual flag is clear."""
    meter = UT161E(FakeUt161Transport(mode=0x06, range_index=4))

    state = await meter.read_data()

    assert state.function is MeasurementFunction.RES2W
    assert state.range_index == 4
    assert state.auto_range is True


@pytest.mark.asyncio
async def test_read_data_reports_no_range_for_a_mode_without_a_table() -> None:
    """NCV has no range table, so the raw nibble is not a real range."""
    meter = UT161E(FakeUt161Transport(mode=0x14, range_index=2))

    state = await meter.read_data()

    assert state.function is None
    assert state.range_index is None
    assert state.auto_range is True


@pytest.mark.asyncio
async def test_measure_maps_the_reading() -> None:
    """The reading carries the value, mode unit, function and display text."""
    fake = FakeUt161Transport(mode=0x02)
    fake.display = " 0.0006"
    meter = UT161E(fake)

    reading = await meter.measure()

    assert reading.value == 0.0006
    assert reading.unit == "V"
    assert reading.function is MeasurementFunction.DCV
    assert reading.overload is False
    assert reading.raw == " 0.0006"


@pytest.mark.asyncio
async def test_measure_maps_an_overload() -> None:
    """An ``OL`` display yields no value and the overload flag."""
    fake = FakeUt161Transport(mode=0x06)
    fake.display = "  OL.  "
    meter = UT161E(fake)

    reading = await meter.measure()

    assert reading.value is None
    assert reading.unit == "OHM"
    assert reading.function is MeasurementFunction.RES2W
    assert reading.overload is True


@pytest.mark.asyncio
async def test_measure_rejects_a_foreign_function() -> None:
    """A named function other than the dialed one cannot be measured."""
    meter = UT161E(FakeUt161Transport(mode=0x02))

    with pytest.raises(NotImplementedError, match="measurement.functions"):
        await meter.measure(MeasurementFunction.ACV)


@pytest.mark.asyncio
async def test_measurement_query_skips_a_leading_ack() -> None:
    """A stale ack before the measurement frame is skipped."""
    fake = FakeUt161Transport(mode=0x02)
    fake.display = " 0.0006"
    fake.ack_queries = 1
    meter = UT161E(fake)

    reading = await meter.measure()

    assert reading.value == 0.0006
    assert fake.queries == [MEASUREMENT_COMMAND, MEASUREMENT_COMMAND]


@pytest.mark.asyncio
async def test_repeated_acks_are_unexpected() -> None:
    """A reply that is ack after the retry bound is an unexpected response."""
    fake = FakeUt161Transport()
    fake.ack_queries = 3
    meter = UT161E(fake)

    with pytest.raises(UnexpectedResponse):
        await meter.measure()

    assert fake.queries == [MEASUREMENT_COMMAND] * 3


@pytest.mark.asyncio
async def test_measurement_retries_past_a_stale_name_frame() -> None:
    """A late name frame answering 0x5E is retried until a measurement arrives."""
    fake = FakeUt161Transport(mode=0x02)
    fake.stale_frames = [fake._name_frame()]
    meter = UT161E(fake)

    state = await meter.read_data()

    assert state.function is MeasurementFunction.DCV
    assert fake.queries == [MEASUREMENT_COMMAND, MEASUREMENT_COMMAND]


@pytest.mark.asyncio
async def test_measurement_rejects_a_wrong_shaped_reply_until_the_bound() -> None:
    """A query that never yields a fourteen-byte payload is unexpected."""
    fake = FakeUt161Transport()
    fake.stale_frames = [fake._name_frame()] * 3
    meter = UT161E(fake)

    with pytest.raises(UnexpectedResponse, match="0x5E"):
        await meter.measure()

    assert fake.queries == [MEASUREMENT_COMMAND] * 3


@pytest.mark.asyncio
async def test_get_range_returns_the_frame_index() -> None:
    """The selected range is the frame's range nibble."""
    meter = UT161E(FakeUt161Transport(mode=0x02, range_index=2, manual=True))

    assert await meter.get_range() == 2


@pytest.mark.asyncio
async def test_get_range_rejects_a_foreign_function() -> None:
    """Querying another function's range is unsupported."""
    meter = UT161E(FakeUt161Transport(mode=0x02))

    with pytest.raises(NotImplementedError, match="measurement.functions"):
        await meter.get_range(MeasurementFunction.ACV)


@pytest.mark.asyncio
async def test_get_range_rejects_a_mode_without_a_range_table() -> None:
    """NCV has no range table, so the range nibble is not a range index."""
    meter = UT161E(FakeUt161Transport(mode=0x14, range_index=2))

    with pytest.raises(NotImplementedError, match="0x14"):
        await meter.get_range()


@pytest.mark.asyncio
async def test_set_range_cycles_to_a_target() -> None:
    """From auto, the first press locks the rung and each later press steps."""
    fake = FakeUt161Transport(mode=0x02, range_index=0)
    meter = UT161E(fake)

    await meter.set_range(2)

    assert fake.manual is True
    assert fake.range_index == 2
    assert fake.commands == [RANGE_COMMAND, RANGE_COMMAND, RANGE_COMMAND]


@pytest.mark.asyncio
async def test_set_range_cycles_back_to_the_first_rung() -> None:
    """The range steps wrap from the last rung to the first."""
    fake = FakeUt161Transport(mode=0x02, range_index=3, manual=True)
    meter = UT161E(fake)

    await meter.set_range(0)

    assert fake.range_index == 0
    assert fake.commands == [RANGE_COMMAND]


@pytest.mark.asyncio
async def test_set_range_min_selects_the_smallest_rung() -> None:
    """``MIN`` resolves to the entry with the smallest full scale."""
    fake = FakeUt161Transport(mode=0x02, range_index=3, manual=True)
    meter = UT161E(fake)

    await meter.set_range(RangeSelector.MIN)

    assert fake.range_index == 0


@pytest.mark.asyncio
async def test_set_range_max_selects_the_largest_rung() -> None:
    """``MAX`` resolves to the entry with the largest full scale."""
    fake = FakeUt161Transport(mode=0x02, range_index=0)
    meter = UT161E(fake)

    await meter.set_range(RangeSelector.MAX)

    assert fake.manual is True
    assert fake.range_index == 3


@pytest.mark.asyncio
async def test_set_range_settles_before_pressing_again() -> None:
    """A lagging meter is polled after each press, so the rung never wraps."""
    fake = FakeUt161Transport(mode=0x02, range_index=0)
    fake.range_lag = 1
    meter = UT161E(fake)

    await meter.set_range(3)

    assert fake.manual is True
    assert fake.range_index == 3
    # One locking press from auto, then exactly three stepping presses.
    assert fake.commands == [RANGE_COMMAND] * 4


@pytest.mark.asyncio
async def test_set_range_does_not_wrap_on_a_lagging_meter() -> None:
    """``MAX`` from the first rung stops at index 3 without passing it."""
    fake = FakeUt161Transport(mode=0x02, range_index=0, manual=True)
    fake.range_lag = 1
    meter = UT161E(fake)

    await meter.set_range(RangeSelector.MAX)

    assert fake.range_index == 3
    assert fake.commands == [RANGE_COMMAND] * 3


@pytest.mark.asyncio
async def test_set_range_default_restores_auto_range() -> None:
    """``DEF`` delegates the choice back to the meter."""
    fake = FakeUt161Transport(mode=0x02, range_index=1, manual=True)
    meter = UT161E(fake)

    await meter.set_range(RangeSelector.DEF)

    assert fake.manual is False
    assert fake.commands == [AUTO_COMMAND]


@pytest.mark.asyncio
async def test_set_range_default_rejected_without_a_range_table() -> None:
    """``DEF`` needs auto-range, which a tableless mode cannot provide."""
    fake = FakeUt161Transport(mode=0x14, manual=True)
    meter = UT161E(fake)

    with pytest.raises(NotImplementedError, match="no auto-range"):
        await meter.set_range(RangeSelector.DEF)

    assert fake.manual is True
    assert fake.commands == []


@pytest.mark.asyncio
async def test_set_range_min_rejected_on_the_frequency_mode() -> None:
    """The frequency function is auto-range only: ``0x46`` is ignored."""
    fake = FakeUt161Transport(mode=0x04, range_index=1)
    fake.display = " 49.99 "
    meter = UT161E(fake)

    with pytest.raises(NotImplementedError, match="no manual range"):
        await meter.set_range(RangeSelector.MIN)

    assert fake.commands == []


@pytest.mark.asyncio
async def test_set_range_default_works_on_the_frequency_mode() -> None:
    """``DEF`` stays a no-op on frequency because auto-range is already on."""
    fake = FakeUt161Transport(mode=0x04, range_index=1)
    fake.display = " 49.99 "
    meter = UT161E(fake)

    await meter.set_range(RangeSelector.DEF)

    assert fake.manual is False
    assert fake.commands == []


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", [0x01, 0x05])
async def test_set_auto_range_true_rejected_on_a_single_range_mode(
    mode: int,
) -> None:
    """A single-range mode has no auto-range, so enabling raises before a write."""
    fake = FakeUt161Transport(mode=mode, manual=True)
    meter = UT161E(fake)

    with pytest.raises(NotImplementedError, match="no auto-range"):
        await meter.set_auto_range(True)

    assert fake.commands == []


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", [0x01, 0x05])
async def test_set_range_default_rejected_on_a_single_range_mode(
    mode: int,
) -> None:
    """``DEF`` delegates to auto-range, which a single-range mode cannot do."""
    fake = FakeUt161Transport(mode=mode, manual=True)
    meter = UT161E(fake)

    with pytest.raises(NotImplementedError, match="no auto-range"):
        await meter.set_range(RangeSelector.DEF)

    assert fake.commands == []


@pytest.mark.asyncio
async def test_set_auto_range_rejected_on_the_ampere_position() -> None:
    """The A position has one 20 A range and no auto-range, so enabling raises."""
    fake = FakeUt161Transport(mode=0x10, range_index=1, manual=True)
    meter = UT161E(fake)

    with pytest.raises(NotImplementedError, match="no auto-range"):
        await meter.set_auto_range(True)

    assert fake.manual is True
    assert fake.commands == []


@pytest.mark.asyncio
async def test_reset_on_a_single_range_mode_succeeds() -> None:
    """A single-range function is already at its only range: reset skips auto."""
    fake = FakeUt161Transport(mode=0x01, manual=True, hold=True)
    meter = UT161E(fake)

    await meter.reset()

    assert fake.hold is False
    assert fake.manual is True
    assert AUTO_COMMAND not in fake.commands
    assert RANGE_COMMAND not in fake.commands


@pytest.mark.asyncio
async def test_set_auto_range_false_on_a_single_range_mode_writes_nothing() -> None:
    """Disabling on an already-manual single-range meter is a no-op."""
    fake = FakeUt161Transport(mode=0x01, manual=True)
    meter = UT161E(fake)

    await meter.set_auto_range(False)

    assert fake.commands == []
    assert fake.queries == [MEASUREMENT_COMMAND]


@pytest.mark.asyncio
async def test_set_range_rejects_a_fixed_range_mode() -> None:
    """A mode with no range table cannot accept a manual range."""
    fake = FakeUt161Transport(mode=0x14)
    meter = UT161E(fake)

    with pytest.raises(NotImplementedError, match="measurement.ranges"):
        await meter.set_range(0)

    assert fake.commands == []


@pytest.mark.asyncio
async def test_set_range_rejects_an_out_of_table_index() -> None:
    """An index the dialed mode does not have is rejected before any write."""
    fake = FakeUt161Transport(mode=0x02)
    meter = UT161E(fake)

    with pytest.raises(ValueError):
        await meter.set_range(7)

    assert fake.commands == []


@pytest.mark.asyncio
async def test_set_range_rejects_a_foreign_function() -> None:
    """The function is accepted for symmetry but cannot be selected."""
    meter = UT161E(FakeUt161Transport(mode=0x02))

    with pytest.raises(NotImplementedError, match="measurement.functions"):
        await meter.set_range(1, MeasurementFunction.ACV)


@pytest.mark.asyncio
async def test_set_auto_range_enables_auto() -> None:
    """Enabling auto-range sends the auto command and is verified by a poll."""
    fake = FakeUt161Transport(manual=True, range_index=2)
    meter = UT161E(fake)

    await meter.set_auto_range(True)

    assert fake.manual is False
    assert fake.commands == [AUTO_COMMAND]
    assert fake.queries == [MEASUREMENT_COMMAND, MEASUREMENT_COMMAND]


@pytest.mark.asyncio
async def test_set_auto_range_disables_auto() -> None:
    """Disabling locks the current rung without stepping it."""
    fake = FakeUt161Transport(manual=False, range_index=2)
    meter = UT161E(fake)

    await meter.set_auto_range(False)

    assert fake.manual is True
    assert fake.range_index == 2
    assert fake.commands == [RANGE_COMMAND]


@pytest.mark.asyncio
async def test_set_auto_range_disabled_on_a_manual_meter_writes_nothing() -> None:
    """Disabling an already-manual meter must not press and step the rung."""
    fake = FakeUt161Transport(manual=True, range_index=2)
    meter = UT161E(fake)

    await meter.set_auto_range(False)

    assert fake.commands == []
    assert fake.range_index == 2
    assert fake.queries == [MEASUREMENT_COMMAND]


@pytest.mark.asyncio
async def test_set_auto_range_enabled_on_an_auto_meter_writes_nothing() -> None:
    """Enabling an already-auto meter must not write the auto command."""
    fake = FakeUt161Transport(manual=False, range_index=2)
    meter = UT161E(fake)

    await meter.set_auto_range(True)

    assert fake.commands == []
    assert fake.queries == [MEASUREMENT_COMMAND]


@pytest.mark.asyncio
async def test_get_function_is_unsupported() -> None:
    """The dial selects the function, so no function is advertised."""
    meter = UT161E(FakeUt161Transport())

    with pytest.raises(NotImplementedError, match="measurement.functions"):
        await meter.get_function()


@pytest.mark.asyncio
async def test_set_function_is_unsupported() -> None:
    """The driver cannot move the rotary dial."""
    meter = UT161E(FakeUt161Transport())

    with pytest.raises(NotImplementedError, match="measurement.functions"):
        await meter.set_function(MeasurementFunction.DCV)


@pytest.mark.asyncio
async def test_protocol_defaults_raise_for_unsupported_accessors() -> None:
    """Every optional accessor the model does not advertise raises."""
    meter = UT161E(FakeUt161Transport())

    with pytest.raises(NotImplementedError):
        await meter.read_errors()
    with pytest.raises(NotImplementedError):
        await meter.get_rate()
    with pytest.raises(NotImplementedError):
        await meter.set_rate(Rate.FAST)
    with pytest.raises(NotImplementedError):
        await meter.get_input_impedance()
    with pytest.raises(NotImplementedError):
        await meter.set_input_impedance(InputImpedance.MEG10)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("enter", "attribute"),
    [
        (ENTER_MIN_MAX_COMMAND, "min_max"),
        (ENTER_PEAK_COMMAND, "peak_max"),
    ],
)
async def test_tracking_holds_the_range_and_ignores_auto(
    enter: int, attribute: str
) -> None:
    """Entering MIN/MAX or peak holds the range and ignores ``0x47``."""
    fake = FakeUt161Transport(mode=0x02)
    meter = UT161E(fake)

    await meter._send_command(enter)
    assert (await meter.read_data()).auto_range is False
    assert getattr(fake, attribute) is True

    await meter._send_command(AUTO_COMMAND)
    assert (await meter.read_data()).auto_range is False
    assert getattr(fake, attribute) is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("enter", "exit_command", "attribute"),
    [
        (ENTER_MIN_MAX_COMMAND, EXIT_MIN_MAX_COMMAND, "min_max"),
        (ENTER_PEAK_COMMAND, EXIT_PEAK_COMMAND, "peak_max"),
    ],
)
async def test_exiting_tracking_restores_auto_range(
    enter: int, exit_command: int, attribute: str
) -> None:
    """Exiting MIN/MAX or peak clears the flag and restores auto-range."""
    fake = FakeUt161Transport(mode=0x02)
    meter = UT161E(fake)

    await meter._send_command(enter)
    await meter._send_command(exit_command)
    state = await meter.read_data()

    assert getattr(fake, attribute) is False
    assert state.auto_range is True


@pytest.mark.asyncio
async def test_await_tracking_returns_the_last_read_on_expiry() -> None:
    """A flag that never clears is returned, not raised, after the poll bound."""
    fake = FakeUt161Transport()
    meter = UT161E(fake)

    measurement = await meter._await_tracking(lambda state: False)

    assert measurement.min_max is None
    assert len(fake.queries) == _TRACKING_POLLS


@pytest.mark.asyncio
async def test_reset_from_a_clean_state_writes_nothing() -> None:
    """A meter already neutral needs no control command."""
    fake = FakeUt161Transport(mode=0x02)
    meter = UT161E(fake)

    await meter.reset()

    assert fake.commands == []


@pytest.mark.asyncio
async def test_reset_restores_auto_range_and_clears_hold() -> None:
    """The neutral state clears display hold before restoring auto-range."""
    fake = FakeUt161Transport(manual=True, hold=True)
    meter = UT161E(fake)

    await meter.reset()

    assert fake.manual is False
    assert fake.hold is False
    assert fake.commands == [HOLD_COMMAND, AUTO_COMMAND]


@pytest.mark.asyncio
async def test_reset_exits_min_max() -> None:
    """The neutral state leaves MIN/MAX tracking."""
    fake = FakeUt161Transport(manual=True, min_max=True)
    meter = UT161E(fake)

    await meter.reset()

    assert fake.min_max is False
    assert fake.commands == [EXIT_MIN_MAX_COMMAND]


@pytest.mark.asyncio
async def test_reset_exits_peak_tracking() -> None:
    """A peak flag is tracking even when MIN/MAX is clear."""
    fake = FakeUt161Transport(manual=True, peak_max=True)
    meter = UT161E(fake)

    await meter.reset()

    assert fake.min_max is False
    assert fake.peak_max is False
    assert fake.commands == [EXIT_PEAK_COMMAND]
    assert EXIT_MIN_MAX_COMMAND not in fake.commands


@pytest.mark.asyncio
async def test_reset_exits_min_max_and_peak() -> None:
    """Both tracking modes are left, peak before MIN/MAX."""
    fake = FakeUt161Transport(manual=True, min_max=True, peak_max=True)
    meter = UT161E(fake)

    await meter.reset()

    assert fake.min_max is False
    assert fake.peak_max is False
    assert fake.commands == [EXIT_PEAK_COMMAND, EXIT_MIN_MAX_COMMAND]


@pytest.mark.asyncio
async def test_reset_exits_min_max_before_restoring_auto() -> None:
    """MIN/MAX holds the range manual, so reset leaves it before auto-range."""
    fake = FakeUt161Transport(mode=0x02)
    meter = UT161E(fake)
    await meter._send_command(ENTER_MIN_MAX_COMMAND)

    await meter.reset()

    measurement = await meter._measurement()
    assert measurement.auto_range is True
    assert measurement.min_max is None
    assert EXIT_MIN_MAX_COMMAND in fake.commands
    exit_position = fake.commands.index(EXIT_MIN_MAX_COMMAND)
    auto_positions = [
        position
        for position, command in enumerate(fake.commands)
        if command == AUTO_COMMAND
    ]
    assert all(exit_position < position for position in auto_positions)


@pytest.mark.asyncio
async def test_reset_exits_peak_before_restoring_auto() -> None:
    """Peak holds the range manual, so reset leaves it before auto-range."""
    fake = FakeUt161Transport(mode=0x02)
    meter = UT161E(fake)
    await meter._send_command(ENTER_PEAK_COMMAND)

    await meter.reset()

    measurement = await meter._measurement()
    assert measurement.auto_range is True
    assert measurement.peak is None
    assert EXIT_PEAK_COMMAND in fake.commands
    exit_position = fake.commands.index(EXIT_PEAK_COMMAND)
    auto_positions = [
        position
        for position, command in enumerate(fake.commands)
        if command == AUTO_COMMAND
    ]
    assert all(exit_position < position for position in auto_positions)


@pytest.mark.asyncio
async def test_reset_skips_auto_range_without_the_capability() -> None:
    """The generic driver resets without the auto-range write it cannot do."""
    fake = FakeUt161Transport(manual=True, hold=True, min_max=True)
    meter = UT161(fake)

    await meter.reset()

    assert fake.manual is False  # 0x42 restores auto-range on the meter itself
    assert fake.hold is False
    assert fake.min_max is False
    assert AUTO_COMMAND not in fake.commands
    assert RANGE_COMMAND not in fake.commands


@pytest.mark.asyncio
async def test_recover_resets_the_transport() -> None:
    """Recovery delegates to the transport reset."""
    fake = FakeUt161Transport()
    meter = UT161E(fake)

    await meter.recover()

    assert fake.reset_count == 1


@pytest.mark.asyncio
async def test_close_closes_the_transport() -> None:
    """Closing the driver closes the byte pipe."""
    fake = FakeUt161Transport()
    meter = UT161E(fake)

    await meter.close()

    assert fake.is_open is False
    assert fake.close_count == 1


@pytest.mark.asyncio
async def test_generic_driver_advertises_no_capability() -> None:
    """The unbound UT161 gates every optional accessor on its empty set."""
    meter = UT161(FakeUt161Transport())

    with pytest.raises(NotImplementedError, match="capability: identity"):
        await meter.identify()
    with pytest.raises(NotImplementedError, match="measurement.ranges"):
        await meter.get_range()
    with pytest.raises(NotImplementedError, match="measurement.ranges"):
        await meter.set_range(0)
    with pytest.raises(NotImplementedError, match="measurement.auto_range"):
        await meter.set_auto_range(True)


def test_capability_set_matches_the_model() -> None:
    """The advertised capabilities are the frozen §12 decision."""
    capabilities = UT161E_CAPABILITIES

    assert capabilities.measurement.functions == ()
    assert capabilities.measurement.auto_range == Access(read=True, write=True)
    assert capabilities.identity == Access(read=True)
    assert capabilities.error_queue == Access()
    assert capabilities.command_set == Access()
    assert not capabilities.input_impedance
    assert capabilities.specifications.digits == 4.5
    assert capabilities.specifications.max_dcv_v == 1000.0
    assert capabilities.specifications.max_acv_v == 1000.0
    assert capabilities.specifications.max_current_a == 20.0
    assert capabilities.specifications.max_resistance_ohm == 220e6
    assert capabilities.specifications.best_dcv_resolution_v == 1e-5
    assert capabilities.specifications.continuity_max_ohm is None
    assert capabilities.specifications.diode_max_v == 2.2


def test_capability_set_lists_the_primary_range_tables() -> None:
    """The coarse range map enables manual ranging for every ranged function."""
    ranges = UT161E_CAPABILITIES.measurement.ranges

    assert ranges[MeasurementFunction.DCV] == RANGES_BY_MODE[0x02]
    assert ranges[MeasurementFunction.ACV] == RANGES_BY_MODE[0x00]
    assert ranges[MeasurementFunction.RES2W] == RANGES_BY_MODE[0x06]
    assert ranges[MeasurementFunction.CAP] == RANGES_BY_MODE[0x09]
    assert ranges[MeasurementFunction.FREQ] == RANGES_BY_MODE[0x04]


def test_driver_satisfies_the_protocol() -> None:
    """The driver is structurally a ``DigitalMultimeterProtocol``."""
    assert isinstance(UT161E(FakeUt161Transport()), DigitalMultimeterProtocol)
