"""Generic UNI-T UT161 digital multimeter driver.

:class:`UT161` drives the meter over the binary UT161 frame protocol. It
implements the whole
:class:`~scietex.hal.dmm.base.protocol.DigitalMultimeterProtocol`, but
advertises no capability by itself: the base class controls nothing beyond
connect, close, snapshot, measure, reset and recover, and every optional
accessor raises ``NotImplementedError`` until a model overrides the capability
set. :class:`~scietex.hal.dmm.unit.ut161.ut161e.UT161E` is the first concrete
model.

**The dial selects the function.** The USB protocol cannot move the rotary
dial, so no function is advertised and ``get_function``/``set_function`` always
raise. ``read_data`` and ``measure`` still report the *current* function decoded
from the mode byte; duty, hFE and NCV have no enum member and report ``None``.

**Control commands are fire-and-forget.** A control command may answer an
acknowledgement or nothing, and an acknowledgement is not proof the command took
effect. The driver therefore sends control commands with ``write`` and observes
the effect by polling a measurement frame, skipping a leading ack.

Classes:
    UT161: The generic UNI-T UT161-family driver.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import ClassVar, Final

from ...base.capabilities import DmmCapabilities, MeasurementFunction, RangeSelector
from ...base.data import DmmState, Identity, Reading
from ...base.errors import UnexpectedResponse
from ...base.protocol import DigitalMultimeterProtocol
from ...base.transport import TransportProtocol
from .codes import AUTO_ONLY_MODES, AUTO_RANGE_MODES, RANGES_BY_MODE
from .frames import (
    MEASUREMENT_LENGTH,
    Measurement,
    build_command,
    is_ack,
    parse_frame,
    parse_measurement,
)

_EXIT_MIN_MAX_COMMAND: Final = 0x42
"""Leave MIN/MAX tracking."""

_EXIT_PEAK_COMMAND: Final = 0x4E
"""Leave peak tracking."""

_RANGE_COMMAND: Final = 0x46
"""Lock the current rung, then step one rung per press, wrapping."""

_AUTO_COMMAND: Final = 0x47
"""Return to auto-range."""

_HOLD_COMMAND: Final = 0x4A
"""Toggle display hold."""

_MEASUREMENT_COMMAND: Final = 0x5E
"""Request one measurement frame."""

_NAME_COMMAND: Final = 0x5F
"""Request the model-name frame."""

_MEASUREMENT_PAYLOAD: Final = MEASUREMENT_LENGTH - 2
"""Measurement payload size: the frame's LEN byte minus its two checksum bytes."""

_MAX_QUERY_ATTEMPTS: Final = 3
"""Total queries per request; the accepted reply counts, so at most two stale
or acknowledgement frames are skipped."""

_RANGE_POLLS: Final = 3
"""Most measurement polls one control command may take to show its effect."""

_TRACKING_POLLS: Final = 4
"""Frames one exit command may need before its flag clears."""

_RANGE_SETTLE_POLLS: Final = 4
"""Most measurement polls one range press may take to show its effect."""

_MODEL_NAME: Final = "UNI-T"
"""The vendor the driver knows; the device reports only the model."""


class UT161(DigitalMultimeterProtocol):
    """
    The generic UNI-T UT161-family driver.

    Every method of the digital multimeter contract is implemented; the
    optional ones are gated by :attr:`capabilities`, so this base class controls
    nothing beyond connect, close, snapshot, measure, reset and recover.

    Attributes:
        MODEL: The model string the driver verifies during :meth:`connect`. The
            base class matches nothing concrete.
        capabilities: The advertised feature set. Empty, so optional accessors
            raise ``NotImplementedError`` until a model overrides it.
    """

    MODEL: ClassVar[str] = "UT161"
    capabilities: ClassVar[DmmCapabilities] = DmmCapabilities()

    def __init__(
        self,
        transport: TransportProtocol,
        *,
        timeout: float = 1.5,
    ) -> None:
        """
        Args:
            transport: The byte pipe to the meter.
            timeout: Per-query deadline in seconds.
        """
        self._transport = transport
        self._timeout = timeout
        self._name: str | None = None

    async def connect(self) -> bool | None:
        """
        Open the transport and verify the model name.

        Returns:
            bool | None: ``True`` when the meter answers as :attr:`MODEL`,
            ``False`` when it answers as another model.

        Raises:
            TransportError: The transport could not be opened.
            UnexpectedResponse: The name reply is not a decodable name frame.
        """
        await self._transport.open()
        name = await self._fetch_name()
        return name == self.MODEL

    async def close(self) -> None:
        """Close the transport to the meter."""
        await self._transport.close()

    async def identify(self) -> Identity:
        """
        Return the meter identity.

        The device reports only its model name, so the vendor is a constant the
        driver knows and the serial and firmware strings are empty. A connection
        is required: :meth:`connect` opens the transport and caches the name;
        this method reuses that cache and never opens the transport itself, so a
        caller that skipped :meth:`connect` must open the transport first.

        Returns:
            Identity: The vendor, model and raw name.

        Raises:
            NotImplementedError: ``capabilities.identity`` denies reading.
            TransportClosed: The transport is not open.
            UnexpectedResponse: The name reply is not a decodable name frame.
        """
        if not self.capabilities.identity.read:
            raise NotImplementedError(
                f"{type(self).__name__} does not implement identify(); "
                "capability: identity"
            )
        name = self._name if self._name else await self._fetch_name()
        return Identity(
            vendor=_MODEL_NAME,
            model=name,
            serial="",
            firmware="",
            raw=name,
        )

    async def read_data(self) -> DmmState:
        """
        Read the selected function, range and switches.

        One measurement frame reports all three. The protocol reports no
        integration rate, input impedance, command set or trigger source, so
        those fields stay ``None``.

        Returns:
            DmmState: The current snapshot.
        """
        measurement = await self._measurement()
        table = RANGES_BY_MODE.get(measurement.mode)
        return DmmState(
            function=measurement.function,
            range_index=measurement.range_index if table is not None else None,
            auto_range=measurement.auto_range,
            rate=None,
            input_impedance=None,
            command_set=None,
            trigger_source=None,
        )

    async def measure(self, function: MeasurementFunction | None = None) -> Reading:
        """
        Take one measurement.

        Args:
            function: The function to measure, or ``None`` for the currently
                dialed function. A driver cannot move the dial, so a named
                function that differs from the current one is rejected.

        Returns:
            Reading: The value, its unit, the function and the overload flag.
            ``raw`` is the seven-character display field.

        Raises:
            NotImplementedError: ``function`` names a function other than the
                dialed one.
        """
        measurement = await self._measurement()
        self._require_current_function(function, measurement.function)
        return Reading(
            value=measurement.value,
            unit=measurement.unit,
            function=measurement.function,
            overload=measurement.overload,
            raw=measurement.display,
        )

    async def get_function(self) -> MeasurementFunction:
        """
        Read the selected measurement function.

        The dial selects the function and the driver cannot move it, so no
        function is advertised.

        Raises:
            NotImplementedError: Always; ``capabilities.measurement.functions``
                is empty.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not implement get_function(); "
            "capability: measurement.functions"
        )

    async def set_function(self, function: MeasurementFunction) -> None:
        """
        Select a measurement function.

        Args:
            function: The function to select.

        Raises:
            NotImplementedError: Always; ``capabilities.measurement.functions``
                is empty.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not implement set_function(); "
            "capability: measurement.functions"
        )

    async def get_range(self, function: MeasurementFunction | None = None) -> int:
        """
        Read the selected fixed range index.

        Args:
            function: The function to query, or ``None`` for the currently
                dialed function. A different function is rejected because the
                dial cannot be moved.

        Returns:
            int: The device range index of the current measurement frame.

        Raises:
            NotImplementedError: ``capabilities.measurement.ranges`` is empty,
                ``function`` names a function other than the dialed one, or the
                dialed mode has no enumerated range table.
        """
        if not self.capabilities.measurement.ranges:
            raise NotImplementedError(
                f"{type(self).__name__} does not implement get_range(); "
                "capability: measurement.ranges"
            )
        measurement = await self._measurement()
        self._require_current_function(function, measurement.function)
        if RANGES_BY_MODE.get(measurement.mode) is None:
            raise NotImplementedError(
                f"{type(self).__name__} cannot report a range in mode "
                f"0x{measurement.mode:02X}; capability: measurement.ranges"
            )
        return measurement.range_index

    async def set_range(
        self,
        selector: int | RangeSelector,
        function: MeasurementFunction | None = None,
    ) -> None:
        """
        Select a fixed range or delegate the choice to the meter.

        The meter has no range-set command: each ``0x46`` press locks the
        current rung on the first press and steps one rung on every later press,
        wrapping at the end of the table. The first press from auto therefore
        flips the manual flag without moving the index; every later press moves
        the index one rung.

        The meter reports a press about 120-260 ms later, longer than one
        measurement query, so counting presses over-runs and can wrap past the
        target. Each press is therefore followed by a settle poll, and the next
        press is sent only once the previous one is visible. A genuinely lost
        press leaves the state unchanged, and the outer loop presses again.

        ``RangeSelector.DEF`` restores auto-range, so it needs a dialed mode whose
        function has auto-range and raises ``NotImplementedError`` otherwise.
        ``MIN`` and ``MAX`` pick the smallest and largest full scale of the
        dialed mode. A numeric index is validated against that mode's table
        before anything is written.

        Args:
            selector: A device range index, or a ``MIN``/``MAX``/``DEF``
                sentinel.
            function: The function to configure, or ``None`` for the currently
                dialed function. A different function is rejected because the
                dial cannot be moved.

        Raises:
            NotImplementedError: ``capabilities.measurement.ranges`` is empty,
                ``function`` names a function other than the dialed one, the
                dialed mode has no enumerated range table, ``DEF`` is asked on a
                mode without auto-range, or the dialed mode is auto-range only.
            ValueError: ``selector`` is an index the dialed mode does not have.
            UnexpectedResponse: The range did not settle on the target within
                the cycling bound.
        """
        if not self.capabilities.measurement.ranges:
            raise NotImplementedError(
                f"{type(self).__name__} does not implement set_range(); "
                "capability: measurement.ranges"
            )
        measurement = await self._measurement()
        self._require_current_function(function, measurement.function)

        if isinstance(selector, RangeSelector) and selector is RangeSelector.DEF:
            await self.set_auto_range(True)
            return

        if measurement.mode in AUTO_ONLY_MODES:
            raise NotImplementedError(
                f"mode 0x{measurement.mode:02X} has no manual range; it is "
                "auto-range only"
            )

        table = RANGES_BY_MODE.get(measurement.mode)
        if table is None:
            raise NotImplementedError(
                f"{type(self).__name__} cannot select a range in mode "
                f"0x{measurement.mode:02X}; capability: measurement.ranges"
            )

        if isinstance(selector, RangeSelector):
            if selector is RangeSelector.MIN:
                target = min(table, key=lambda item: item.full_scale).index
            elif selector is RangeSelector.MAX:
                target = max(table, key=lambda item: item.full_scale).index
            else:
                raise ValueError(f"unsupported range selector: {selector!r}")
        else:
            if not any(item.index == selector for item in table):
                valid = ", ".join(str(item.index) for item in table)
                raise ValueError(
                    f"mode 0x{measurement.mode:02X} has no range index "
                    f"{selector}; valid: {valid}"
                )
            target = selector

        attempts = 2 * len(table) + 2
        for _ in range(attempts):
            if measurement.auto_range is False and measurement.range_index == target:
                return
            before = measurement
            await self._send_command(_RANGE_COMMAND)
            measurement = await self._settle_range(before)
        if measurement.auto_range is False and measurement.range_index == target:
            return
        raise UnexpectedResponse(
            f"range did not settle on index {target} within {attempts} polls"
        )

    async def set_auto_range(self, enabled: bool) -> None:
        """
        Switch auto-range on or off.

        The current state is read first, so switching to the state the meter
        already reports writes nothing. In particular, disabling on a manual
        meter is a no-op and does not press ``0x46``: that press would step the
        rung and silently change the selected range. A real switch sends the
        auto command or one locking range press, then confirms it by polling the
        next measurement frames.

        Enabling needs a dialed mode with auto-range: a single-range function
        (mV, duty, continuity, diode, hFE, NCV) has no auto-range to switch to
        (the meter ignores ``0x47``), so asking for it raises
        ``NotImplementedError`` instead of timing out. Disabling is unaffected.

        Args:
            enabled: Whether the meter should pick the range itself.

        Raises:
            NotImplementedError: ``capabilities.measurement.auto_range.write``
                is false, or ``enabled`` is true and the dialed mode has no
                auto-range.
            UnexpectedResponse: The switch did not change within the poll bound.
        """
        if not self.capabilities.measurement.auto_range.write:
            raise NotImplementedError(
                f"{type(self).__name__} does not implement set_auto_range(); "
                "capability: measurement.auto_range"
            )
        measurement = await self._measurement()
        if enabled and measurement.mode not in AUTO_RANGE_MODES:
            raise NotImplementedError(
                f"mode 0x{measurement.mode:02X} has no auto-range"
            )
        if measurement.auto_range is enabled:
            return
        await self._send_command(_AUTO_COMMAND if enabled else _RANGE_COMMAND)
        for _ in range(_RANGE_POLLS):
            measurement = await self._measurement()
            if measurement.auto_range == enabled:
                return
        raise UnexpectedResponse(
            f"auto-range did not become {enabled} within {_RANGE_POLLS} polls"
        )

    async def reset(self) -> None:
        """
        Return the meter to a neutral state.

        This is a best-effort neutral state, **not** a factory reset: the meter
        has no power-on-reset command. MIN/MAX and peak tracking hold the range
        manual and ignore the auto command, so tracking is exited before
        auto-range is restored: HOLD is cleared, then peak with ``0x4E``, then
        MIN/MAX with ``0x42``, each only when the meter reports it set. Each
        step is confirmed by polling the next measurement frames. Auto-range is
        restored last, only when the driver advertises
        ``measurement.auto_range.write`` and the live mode has auto-range. A
        single-range function is already at its only range, so there is nothing
        to restore; steps the capability set does not support are skipped rather
        than raising.
        """
        measurement = await self._measurement()
        if measurement.hold:
            await self._send_command(_HOLD_COMMAND)
            measurement = await self._await_tracking(lambda state: not state.hold)
        if measurement.peak is not None:
            await self._send_command(_EXIT_PEAK_COMMAND)
            measurement = await self._await_tracking(lambda state: state.peak is None)
        if measurement.min_max is not None:
            await self._send_command(_EXIT_MIN_MAX_COMMAND)
            measurement = await self._await_tracking(
                lambda state: state.min_max is None
            )
        if (
            self.capabilities.measurement.auto_range.write
            and measurement.mode in AUTO_RANGE_MODES
        ):
            await self.set_auto_range(True)

    async def recover(self) -> None:
        """Reset the byte pipe after a failed transfer."""
        await self._transport.reset()

    async def _fetch_name(self) -> str:
        payload = await self._query_frame(
            _NAME_COMMAND,
            skip_ack=True,
            accepts=lambda payload: bool(payload),
        )
        try:
            name = payload.decode("ascii")
        except UnicodeDecodeError as exc:
            raise UnexpectedResponse(f"non-ASCII name reply: {payload!r}") from exc
        self._name = name
        return name

    async def _measurement(self) -> Measurement:
        payload = await self._query_frame(
            _MEASUREMENT_COMMAND,
            skip_ack=True,
            accepts=lambda payload: len(payload) == _MEASUREMENT_PAYLOAD,
        )
        return parse_measurement(payload)

    async def _query_frame(
        self,
        command: int,
        *,
        skip_ack: bool,
        accepts: Callable[[bytes], bool] | None = None,
    ) -> bytes:
        def acceptable(payload: bytes) -> bool:
            if skip_ack and is_ack(payload):
                return False
            return accepts is None or accepts(payload)

        for _ in range(_MAX_QUERY_ATTEMPTS):
            payload = await self._read_frame(command)
            if acceptable(payload):
                return payload
        raise UnexpectedResponse(
            f"command 0x{command:02X} answered no acceptable reply in "
            f"{_MAX_QUERY_ATTEMPTS} attempts"
        )

    async def _read_frame(self, command: int) -> bytes:
        raw = await self._transport.query(build_command(command), timeout=self._timeout)
        return parse_frame(raw)

    async def _send_command(self, command: int) -> None:
        await self._transport.write(build_command(command))

    async def _settle_range(self, before: Measurement) -> Measurement:
        """
        Poll until one range press is visible, or the poll bound expires.

        The meter reports a press about 120-260 ms later, longer than one
        measurement query, so the first read after the press can still show the
        old range. The first press from auto only locks the rung (the manual
        flag flips, the index stays); a later press moves the index one rung.
        A press that was genuinely lost leaves the state unchanged and the
        caller presses again.
        """
        measurement = await self._measurement()
        for _ in range(_RANGE_SETTLE_POLLS - 1):
            if self._range_moved(before, measurement):
                break
            measurement = await self._measurement()
        return measurement

    @staticmethod
    def _range_moved(before: Measurement, after: Measurement) -> bool:
        """Whether a press is visible: manual now, and locked or stepped."""
        return after.auto_range is False and (
            before.auto_range is True or after.range_index != before.range_index
        )

    async def _await_tracking(self, done: Callable[[Measurement], bool]) -> Measurement:
        """
        Poll until an exit command's effect is visible, or the bound expires.

        An exit command takes effect about one frame later, so the first read
        after it can still carry the old flag. Polling confirms the flag is gone
        before the next step; returning the last read on expiry keeps reset
        best-effort, because a lingering flag must not abort the remaining steps
        and the stale read would otherwise trigger a second send or an
        auto-range call while the range is still held.
        """
        measurement = await self._measurement()
        for _ in range(_TRACKING_POLLS - 1):
            if done(measurement):
                return measurement
            measurement = await self._measurement()
        return measurement

    def _require_current_function(
        self,
        request: MeasurementFunction | None,
        current: MeasurementFunction | None,
    ) -> None:
        if request is not None and request != current:
            raise NotImplementedError(
                f"{type(self).__name__} cannot select a function; "
                "capability: measurement.functions"
            )
