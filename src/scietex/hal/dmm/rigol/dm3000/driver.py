"""Generic RIGOL DM3000-family digital multimeter driver.

:class:`DM3000` implements the whole
:class:`~scietex.hal.dmm.base.protocol.DigitalMultimeterProtocol` against the
RIGOL dialect. It advertises no capability by itself, so every optional accessor
raises ``NotImplementedError`` until a concrete model overrides the capability
set; :class:`~scietex.hal.dmm.rigol.dm3000.dm3058e.DM3058E` is the first such
model.

The driver keeps no instrument state: every snapshot is queried from the device.
The one exception is the identity parsed during :meth:`DM3000.connect`, which is
a static string and is reused by :meth:`DM3000.identify` instead of querying the
device a second time.

Configuration writes are followed by a ``SYST:ERR?`` drain, because the device
accepts an out-of-table range or a rate on a function that has none without
raising: only the error queue reports the rejected command. Measurement queries
are not followed by a drain.

Auto-range has no query on this device, so :attr:`DmmState.auto_range` is always
``None``. The DC input impedance query reports ``10M`` even after ``10G`` was
accepted, so :meth:`DM3000.read_data` reports the impedance only when the device
answers with a value it can trust.

Classes:
    DM3000: The generic RIGOL DM3000-family driver.
"""

from __future__ import annotations

from typing import ClassVar

from ...base.capabilities import (
    CommandSet,
    DmmCapabilities,
    InputImpedance,
    MeasurementFunction,
    RangeSelector,
    Rate,
)
from ...base.data import DmmState, Identity, Reading
from ...base.errors import ScpiError, UnexpectedResponse
from ...base.transport import MAX_ERROR_DRAIN, TransportProtocol
from .dialect import DM3000Dialect
from .ranges import OVERLOAD_THRESHOLD, unit_for


class DM3000:
    """
    The generic RIGOL DM3000-family driver.

    Every method of the digital multimeter contract is implemented; the optional
    ones are gated by :attr:`capabilities`, so this base class alone controls
    nothing beyond connect, close, snapshot, measure, reset and recover.

    Attributes:
        MODEL: The model string the driver verifies during
            :meth:`connect`. The base class matches nothing concrete.
        capabilities: The advertised feature set. Empty, so optional accessors
            raise ``NotImplementedError`` until a model overrides it.
    """

    MODEL: ClassVar[str] = "DM3000"
    capabilities: ClassVar[DmmCapabilities] = DmmCapabilities()

    def __init__(
        self,
        transport: TransportProtocol,
        *,
        dialect: DM3000Dialect | None = None,
        timeout: float = 4.5,
    ) -> None:
        """
        Args:
            transport: The byte pipe to the meter.
            dialect: The command vocabulary, or ``None`` for the RIGOL dialect.
            timeout: Per-query deadline in seconds.
        """
        self._transport = transport
        self._dialect = dialect if dialect is not None else DM3000Dialect()
        self._timeout = timeout
        self._identity: Identity | None = None

    @property
    def supports_auto_range(self) -> bool:
        """Whether the meter exposes the auto-range switch."""
        return bool(self.capabilities.measurement.auto_range)

    @property
    def supports_input_impedance(self) -> bool:
        """Whether the meter exposes the DC input impedance switch."""
        return bool(self.capabilities.input_impedance)

    @property
    def can_set_range(self) -> bool:
        """Whether a fixed range can be selected."""
        return any(self.capabilities.measurement.ranges.values())

    @property
    def can_set_rate(self) -> bool:
        """Whether the integration rate can be written."""
        return self.capabilities.measurement.rate.write

    async def connect(self) -> bool | None:
        """
        Open the transport, force the RIGOL command set and verify the model.

        The device persists the last command set across sessions, so the RIGOL
        selection is sent unconditionally: a leftover ``AGILENT`` would reject
        every later command.

        Returns:
            bool | None: ``True`` when the model matches :attr:`MODEL`,
            ``False`` when the device answered as another model, ``None`` when
            the identity could not be parsed.

        Raises:
            TransportError: The transport could not be opened or the identity
                query failed.
        """
        await self._transport.open()
        await self._write(self._dialect.set_command_set(CommandSet.RIGOL))
        await self._write(self._dialect.clear_status())
        try:
            identity = self._dialect.parse_identity(
                await self._query(self._dialect.identify())
            )
        except UnexpectedResponse:
            self._identity = None
            return None
        self._identity = identity
        return identity.model == self.MODEL

    async def close(self) -> None:
        """Close the transport to the meter."""
        await self._transport.close()

    async def identify(self) -> Identity:
        """
        Return the meter identity.

        Returns:
            Identity: The identity parsed during :meth:`connect`, or a freshly
            queried one when the driver was never connected.

        Raises:
            NotImplementedError: ``capabilities.identity`` denies reading.
        """
        if not self.capabilities.identity.read:
            raise NotImplementedError(
                f"{type(self).__name__} does not implement identify(); "
                "capability: identity"
            )
        if self._identity is None:
            self._identity = self._dialect.parse_identity(
                await self._query(self._dialect.identify())
            )
        return self._identity

    async def read_errors(self) -> tuple[ScpiError, ...]:
        """
        Drain the device error queue.

        Entries are returned in the order the meter reports them, up to
        :data:`~scietex.hal.dmm.base.transport.MAX_ERROR_DRAIN` entries.

        Returns:
            tuple[ScpiError, ...]: The pending errors, or ``()`` when the queue
            is empty.

        Raises:
            NotImplementedError: ``capabilities.error_queue`` denies reading.
        """
        if not self.capabilities.error_queue.read:
            raise NotImplementedError(
                f"{type(self).__name__} does not implement read_errors(); "
                "capability: error_queue"
            )
        errors: list[ScpiError] = []
        for _ in range(MAX_ERROR_DRAIN):
            error = await self._read_error()
            if error is None:
                break
            errors.append(error)
        return tuple(errors)

    async def reset(self) -> None:
        """Reset the meter, clear its status and select the RIGOL command set."""
        await self._write(self._dialect.reset())
        await self._write(self._dialect.clear_status())
        await self._write(self._dialect.set_command_set(CommandSet.RIGOL))

    async def recover(self) -> None:
        """Reset the byte pipe, clear the status and drain the error queue."""
        await self._transport.reset()
        await self._write(self._dialect.clear_status())
        await self._drain_errors(None)

    async def get_function(self) -> MeasurementFunction:
        """
        Read the selected measurement function.

        Returns:
            MeasurementFunction: The function the meter currently measures.

        Raises:
            NotImplementedError: ``capabilities.measurement.functions`` is empty.
        """
        if not self.capabilities.measurement.functions:
            raise NotImplementedError(
                f"{type(self).__name__} does not implement get_function(); "
                "capability: measurement.functions"
            )
        return self._dialect.parse_function(await self._query(self._dialect.function()))

    async def set_function(self, function: MeasurementFunction) -> None:
        """
        Select a measurement function.

        Args:
            function: The function to select.

        Raises:
            NotImplementedError: ``capabilities.measurement.functions`` is empty.
            ScpiError: The device rejected the command.
        """
        if not self.capabilities.measurement.functions:
            raise NotImplementedError(
                f"{type(self).__name__} does not implement set_function(); "
                "capability: measurement.functions"
            )
        header = self._dialect.set_function(function)
        await self._write(header)
        await self._drain_errors(header)

    async def get_range(self, function: MeasurementFunction | None = None) -> int:
        """
        Read the selected fixed range index.

        Args:
            function: The function to query, or ``None`` for the currently
                selected function.

        Returns:
            int: The device range index.

        Raises:
            NotImplementedError: ``capabilities.measurement.ranges`` has no
                table for the queried function.
        """
        if not self.capabilities.measurement.ranges:
            raise NotImplementedError(
                f"{type(self).__name__} does not implement get_range(); "
                "capability: measurement.ranges"
            )
        selected = await self._resolve_function(function)
        if not self.capabilities.measurement.ranges_for(selected):
            raise NotImplementedError(
                f"{type(self).__name__} does not implement get_range() for "
                f"{selected.name}; capability: measurement.ranges"
            )
        return self._dialect.parse_index(
            await self._query(self._dialect.range_query(selected))
        )

    async def set_range(
        self,
        selector: int | RangeSelector,
        function: MeasurementFunction | None = None,
    ) -> None:
        """
        Select a fixed range or delegate the choice to the meter.

        A fixed range switches the device to manual ranging first. The index is
        validated against the capability table before anything is written, so an
        out-of-table index raises without touching the device.

        Args:
            selector: A device range index, or a ``MIN``/``MAX``/``DEF``
                sentinel.
            function: The function to configure, or ``None`` for the currently
                selected function.

        Raises:
            NotImplementedError: ``capabilities.measurement.ranges`` has no
                table for the configured function.
            ValueError: ``selector`` is an index the function does not have.
            ScpiError: The device rejected the command.
        """
        if not self.capabilities.measurement.ranges:
            raise NotImplementedError(
                f"{type(self).__name__} does not implement set_range(); "
                "capability: measurement.ranges"
            )
        selected = await self._resolve_function(function)
        if not self.capabilities.measurement.ranges_for(selected):
            raise NotImplementedError(
                f"{type(self).__name__} does not implement set_range() for "
                f"{selected.name}; capability: measurement.ranges"
            )
        if isinstance(selector, RangeSelector):
            value: int | RangeSelector = selector
        else:
            if (
                self.capabilities.measurement.range_for_index(selected, selector)
                is None
            ):
                raise ValueError(
                    f"{selected.name} has no range index {selector}; "
                    f"valid: 0..{len(self.capabilities.measurement.ranges_for(selected)) - 1}"
                )
            value = selector
        await self._write(self._dialect.set_measure_mode(auto=False))
        header = self._dialect.set_range(selected, value)
        await self._write(header)
        await self._drain_errors(header)

    async def set_auto_range(self, enabled: bool) -> None:
        """
        Switch auto-range on or off.

        Args:
            enabled: Whether the meter should pick the range itself.

        Raises:
            NotImplementedError: ``capabilities.measurement.auto_range.write``
                is false.
            ScpiError: The device rejected the command.
        """
        if not self.capabilities.measurement.auto_range.write:
            raise NotImplementedError(
                f"{type(self).__name__} does not implement set_auto_range(); "
                "capability: measurement.auto_range"
            )
        header = self._dialect.set_measure_mode(auto=enabled)
        await self._write(header)
        await self._drain_errors(header)

    async def get_rate(self, function: MeasurementFunction | None = None) -> Rate:
        """
        Read the integration rate.

        Args:
            function: The function to query, or ``None`` for the currently
                selected function.

        Returns:
            Rate: The integration rate.

        Raises:
            NotImplementedError: ``capabilities.measurement.rate.read`` is
                false.
            ValueError: The function accepts no integration rate.
        """
        if not self.capabilities.measurement.rate.read:
            raise NotImplementedError(
                f"{type(self).__name__} does not implement get_rate(); "
                "capability: measurement.rate"
            )
        selected = await self._resolve_function(function)
        return self._dialect.parse_rate(
            await self._query(self._dialect.rate_query(selected))
        )

    async def set_rate(
        self, rate: Rate, function: MeasurementFunction | None = None
    ) -> None:
        """
        Set the integration rate.

        Args:
            rate: The rate to apply.
            function: The function to configure, or ``None`` for the currently
                selected function.

        Raises:
            NotImplementedError: ``capabilities.measurement.rate.write`` is
                false.
            ValueError: The function accepts no integration rate.
            ScpiError: The device rejected the command.
        """
        if not self.capabilities.measurement.rate.write:
            raise NotImplementedError(
                f"{type(self).__name__} does not implement set_rate(); "
                "capability: measurement.rate"
            )
        selected = await self._resolve_function(function)
        header = self._dialect.set_rate(selected, rate)
        await self._write(header)
        await self._drain_errors(header)

    async def get_input_impedance(self) -> InputImpedance:
        """
        Read the DC voltage input impedance.

        Returns:
            InputImpedance: The selected impedance.

        Raises:
            NotImplementedError: ``capabilities.input_impedance.access.read``
                is false.
        """
        if not self.capabilities.input_impedance.access.read:
            raise NotImplementedError(
                f"{type(self).__name__} does not implement "
                "get_input_impedance(); capability: input_impedance"
            )
        return self._dialect.parse_input_impedance(
            await self._query(self._dialect.input_impedance_query())
        )

    async def set_input_impedance(self, impedance: InputImpedance) -> None:
        """
        Set the DC voltage input impedance.

        Args:
            impedance: The impedance to select.

        Raises:
            NotImplementedError: ``capabilities.input_impedance.access.write``
                is false.
            ScpiError: The device rejected the command.
        """
        if not self.capabilities.input_impedance.access.write:
            raise NotImplementedError(
                f"{type(self).__name__} does not implement "
                "set_input_impedance(); capability: input_impedance"
            )
        header = self._dialect.set_input_impedance(impedance)
        await self._write(header)
        await self._drain_errors(header)

    async def measure(self, function: MeasurementFunction | None = None) -> Reading:
        """
        Take one measurement.

        Args:
            function: The function to measure, or ``None`` for the currently
                selected function. A named function is selected on the device
                first.

        Returns:
            Reading: The value, its unit, the function and the overload flag.

        Raises:
            ScpiError: The device rejected the function selection.
        """
        if function is None:
            selected = await self.get_function()
        else:
            selected = function
            header = self._dialect.set_function(selected)
            await self._write(header)
            await self._drain_errors(header)
        text = await self._query(self._dialect.measure(selected))
        value = self._dialect.parse_float(text)
        return Reading(
            value=value,
            unit=unit_for(selected),
            function=selected,
            overload=abs(value) >= OVERLOAD_THRESHOLD,
            raw=text,
        )

    async def read_data(self) -> DmmState:
        """
        Read the selected function, range and switches.

        Every field is freshly queried. Fields the device cannot report stay
        ``None``: auto-range has no query at all, and the input impedance is
        only reported when the driver can query it and the answer is a known
        option.

        Returns:
            DmmState: The current snapshot.
        """
        capabilities = self.capabilities
        function: MeasurementFunction | None = None
        if capabilities.measurement.functions:
            function = await self.get_function()

        range_index: int | None = None
        if function is not None and capabilities.measurement.ranges_for(function):
            range_index = await self.get_range(function)

        rate: Rate | None = None
        if (
            function is not None
            and capabilities.measurement.rate.read
            and self._dialect.supports_rate(function)
        ):
            rate = await self.get_rate(function)

        input_impedance: InputImpedance | None = None
        if capabilities.input_impedance.access.read:
            try:
                input_impedance = await self.get_input_impedance()
            except UnexpectedResponse:
                input_impedance = None

        command_set: CommandSet | None = None
        if capabilities.command_set.read:
            try:
                command_set = self._dialect.parse_command_set(
                    await self._query(self._dialect.command_set())
                )
            except UnexpectedResponse:
                command_set = None

        trigger_source = (
            await self._query(self._dialect.trigger_source())
        ).strip() or None

        return DmmState(
            function=function,
            range_index=range_index,
            auto_range=None,
            rate=rate,
            input_impedance=input_impedance,
            command_set=command_set,
            trigger_source=trigger_source,
        )

    async def _resolve_function(
        self, function: MeasurementFunction | None
    ) -> MeasurementFunction:
        if function is not None:
            return function
        return await self.get_function()

    async def _write(self, header: str) -> None:
        await self._transport.write(self._dialect.encode(header))

    async def _query(self, header: str) -> str:
        raw = await self._transport.query(
            self._dialect.encode(header), timeout=self._timeout
        )
        try:
            return raw.decode("ascii")
        except UnicodeDecodeError as exc:
            raise UnexpectedResponse(
                f"non-ASCII response to {header!r}: {raw!r}"
            ) from exc

    async def _read_error(self) -> ScpiError | None:
        return self._dialect.parse_error(await self._query(self._dialect.error_query()))

    async def _drain_errors(self, command: str | None) -> None:
        errors: list[ScpiError] = []
        for _ in range(MAX_ERROR_DRAIN):
            error = await self._read_error()
            if error is None:
                break
            errors.append(error)
        if errors:
            first = errors[0]
            raise ScpiError(first.code, first.message, command=command)
