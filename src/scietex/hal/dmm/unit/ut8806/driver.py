"""Generic UNI-T UT8806E-family digital multimeter driver.

:class:`UT8806` implements the whole
:class:`~scietex.hal.dmm.base.protocol.DigitalMultimeterProtocol` against the
UT8806E SCPI dialect. It advertises no capability by itself, so every optional
accessor raises ``NotImplementedError`` until a concrete model overrides the
capability set; :class:`~scietex.hal.dmm.unit.ut8806.ut8806e.UT8806E` is the
first such model.

The driver keeps no instrument state: every snapshot is queried from the device.
The one exception is the identity parsed during :meth:`UT8806.connect`, which is
a static string and is reused by :meth:`UT8806.identify` instead of querying the
device a second time.

Configuration writes are followed by a ``SYST:ERR:NEXT?`` drain, because the
device accepts an out-of-table range or a rate on a function that has none
without raising: only the error queue reports the rejected command. Measurement
queries are not followed by a drain. The bare ``SYST:ERR?`` form wedges the
USBTMC endpoint on this device, so the dialect always uses the explicit
``:NEXT`` form.

The device reports the selected range as a full-scale value rather than an
index, so :meth:`UT8806.get_range` maps the answer back to the capability table
and :meth:`UT8806.set_range` sends the table entry's full-scale value.

Classes:
    UT8806: The generic UNI-T UT8806E-family driver.
"""

from __future__ import annotations

from typing import ClassVar

from ...base.capabilities import (
    DmmCapabilities,
    InputImpedance,
    MeasurementFunction,
    RangeSelector,
    Rate,
)
from ...base.data import DmmState, Identity, Reading
from ...base.errors import ScpiError, UnexpectedResponse
from ...base.transport import MAX_ERROR_DRAIN, TransportProtocol
from .dialect import UT8806Dialect
from .ranges import range_for_full_scale, unit_for


class UT8806:
    """
    The generic UNI-T UT8806E-family driver.

    Every method of the digital multimeter contract is implemented; the optional
    ones are gated by :attr:`capabilities`, so this base class alone controls
    nothing beyond connect, close, snapshot, measure, reset and recover.

    Attributes:
        MODEL: The model string the driver verifies during
            :meth:`connect`. The base class matches nothing concrete.
        capabilities: The advertised feature set. Empty, so optional accessors
            raise ``NotImplementedError`` until a model overrides it.
    """

    MODEL: ClassVar[str] = "UT8806"
    capabilities: ClassVar[DmmCapabilities] = DmmCapabilities()

    def __init__(
        self,
        transport: TransportProtocol,
        *,
        dialect: UT8806Dialect | None = None,
        timeout: float = 10.0,
    ) -> None:
        """
        Args:
            transport: The byte pipe to the meter.
            dialect: The command vocabulary, or ``None`` for the UT8806E dialect.
            timeout: Per-query deadline in seconds. The default is 10 s because
                an AC measurement takes about 4.8 s over USBTMC and can exceed
                6 s over a 9600-baud serial link, above the transport's 4.5 s
                USBTMC guard.
        """
        self._transport = transport
        self._dialect = dialect if dialect is not None else UT8806Dialect()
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
        Open the transport, clear the status and verify the model.

        Returns:
            bool | None: ``True`` when the model matches :attr:`MODEL`,
            ``False`` when the device answered as another model, ``None`` when
            the identity could not be parsed.

        Raises:
            TransportError: The transport could not be opened or the identity
                query failed.
        """
        await self._transport.open()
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
        """Reset the meter.

        ``*RST`` takes about 4 s to complete on this device, so the driver
        waits for ``*OPC?`` before returning. ``*RST`` already clears the error
        queue; a ``*CLS`` sent after it puts the device into a slow state where
        the next ``FUNC`` write stalls for over 10 s, so it is not sent.
        """
        await self._write(self._dialect.reset())
        await self._query(self._dialect.operation_complete())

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

        The device reports the range as a full-scale value, which is mapped back
        to the capability table entry it belongs to.

        Args:
            function: The function to query, or ``None`` for the currently
                selected function.

        Returns:
            int: The device range index.

        Raises:
            NotImplementedError: ``capabilities.measurement.ranges`` has no
                table for the queried function.
            UnexpectedResponse: The reported full scale matches no table entry.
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
        full_scale = self._dialect.parse_range_value(
            await self._query(self._dialect.range_query(selected))
        )
        entry = range_for_full_scale(selected, full_scale)
        if entry is None:
            raise UnexpectedResponse(
                f"{selected.name} reported unknown range {full_scale!r}"
            )
        return entry.index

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
            value: float | RangeSelector = selector
        else:
            entry = self.capabilities.measurement.range_for_index(selected, selector)
            if entry is None:
                raise ValueError(
                    f"{selected.name} has no range index {selector}; "
                    f"valid: 0..{len(self.capabilities.measurement.ranges_for(selected)) - 1}"
                )
            value = entry.full_scale
        await self._write(self._dialect.set_auto_range(selected, enabled=False))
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
            ValueError: The selected function accepts no range parameter.
            ScpiError: The device rejected the command.
        """
        if not self.capabilities.measurement.auto_range.write:
            raise NotImplementedError(
                f"{type(self).__name__} does not implement set_auto_range(); "
                "capability: measurement.auto_range"
            )
        selected = await self.get_function()
        if not self._dialect.supports_range(selected):
            raise ValueError(f"{selected.name} accepts no range parameter")
        header = self._dialect.set_auto_range(selected, enabled=enabled)
        await self._write(header)
        await self._drain_errors(header)

    async def get_rate(self, function: MeasurementFunction | None = None) -> Rate:
        """
        Read the integration rate.

        The UT8806E exposes NPLC rather than the protocol's F/M/S rate, so the
        capability set does not advertise a rate and this accessor raises.

        Raises:
            NotImplementedError: ``capabilities.measurement.rate.read`` is
                false.
        """
        if not self.capabilities.measurement.rate.read:
            raise NotImplementedError(
                f"{type(self).__name__} does not implement get_rate(); "
                "capability: measurement.rate"
            )
        selected = await self._resolve_function(function)
        raise NotImplementedError(
            f"{type(self).__name__} does not implement get_rate() for "
            f"{selected.name}; capability: measurement.rate"
        )

    async def set_rate(
        self, rate: Rate, function: MeasurementFunction | None = None
    ) -> None:
        """
        Set the integration rate.

        The UT8806E exposes NPLC rather than the protocol's F/M/S rate, so the
        capability set does not advertise a rate and this accessor raises.

        Raises:
            NotImplementedError: ``capabilities.measurement.rate.write`` is
                false.
        """
        if not self.capabilities.measurement.rate.write:
            raise NotImplementedError(
                f"{type(self).__name__} does not implement set_rate(); "
                "capability: measurement.rate"
            )
        selected = await self._resolve_function(function)
        raise NotImplementedError(
            f"{type(self).__name__} does not implement set_rate() for "
            f"{selected.name}; capability: measurement.rate"
        )

    async def get_input_impedance(self) -> InputImpedance:
        """
        Read the DC voltage input impedance.

        The UT8806E exposes no SCPI command for the input impedance, so the
        capability set does not advertise it and this accessor raises.

        Raises:
            NotImplementedError: ``capabilities.input_impedance.access.read``
                is false.
        """
        if not self.capabilities.input_impedance.access.read:
            raise NotImplementedError(
                f"{type(self).__name__} does not implement "
                "get_input_impedance(); capability: input_impedance"
            )
        raise NotImplementedError(
            f"{type(self).__name__} does not implement get_input_impedance(); "
            "capability: input_impedance"
        )

    async def set_input_impedance(self, impedance: InputImpedance) -> None:
        """
        Set the DC voltage input impedance.

        The UT8806E exposes no SCPI command for the input impedance, so the
        capability set does not advertise it and this accessor raises.

        Raises:
            NotImplementedError: ``capabilities.input_impedance.access.write``
                is false.
        """
        if not self.capabilities.input_impedance.access.write:
            raise NotImplementedError(
                f"{type(self).__name__} does not implement "
                "set_input_impedance(); capability: input_impedance"
            )
        raise NotImplementedError(
            f"{type(self).__name__} does not implement set_input_impedance(); "
            "capability: input_impedance"
        )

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
        value, overload = self._dialect.parse_reading(text)
        return Reading(
            value=value,
            unit=unit_for(selected),
            function=selected,
            overload=overload,
            raw=text,
        )

    async def read_data(self) -> DmmState:
        """
        Read the selected function, range and switches.

        Every field is freshly queried. Fields the device cannot report stay
        ``None``: the rate, input impedance, command set and trigger source have
        no query on this device.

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

        auto_range: bool | None = None
        if (
            function is not None
            and capabilities.measurement.auto_range.read
            and self._dialect.supports_range(function)
        ):
            auto_range = self._dialect.parse_bool(
                await self._query(self._dialect.auto_range_query(function))
            )

        return DmmState(
            function=function,
            range_index=range_index,
            auto_range=auto_range,
            rate=None,
            input_impedance=None,
            command_set=None,
            trigger_source=None,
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
