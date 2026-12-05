"""
Digital multimeter driver contract.

This module defines the transport-agnostic contract every digital multimeter
driver implements, plus the capability conveniences that tell a caller which
optional control operations a given meter supports. The contract is deliberately
minimal: a driver must connect, disconnect, read the function/range snapshot and
take a measurement. Every control operation beyond that is advertised through
:attr:`DigitalMultimeterProtocol.capabilities`, so a caller can reject an
unsupported command before dispatching it instead of catching an exception after
the fact.

Every driver I/O call is a coroutine, because the shared transport is
asynchronous: callers must ``await`` :meth:`connect`, :meth:`close`,
:meth:`read_data`, :meth:`measure` and every optional accessor. An optional
accessor raises ``NotImplementedError`` when the capability denies the requested
direction: for example, :meth:`get_rate` requires
``capabilities.measurement.rate.read`` and :meth:`set_rate` requires
``capabilities.measurement.rate.write``. The ``supports_*`` and ``can_*``
properties are pure capability checks over :attr:`capabilities` and stay
synchronous.

:meth:`DigitalMultimeterProtocol.connect` reports model verification as a
tri-state: ``None`` when the implementation has nothing to verify, ``True`` when
the meter identified matches the driver, and ``False`` when the transport opened
but the device answered as a different model. A failure to open raises instead of
returning ``False``, so ``False`` never means "unreachable".

A ``function`` argument of ``None`` on :meth:`measure`, :meth:`get_range`,
:meth:`set_range`, :meth:`get_rate` and :meth:`set_rate` means the currently
selected function. The selected function is read with
:meth:`DigitalMultimeterProtocol.get_function`.

Two failure signals carry different meanings and must not be confused. A
``NotImplementedError`` raised by an optional method means "this driver does not
implement that capability": the feature is absent, so the caller should consult
the capability set and take a different path. A ``None`` field in the snapshot
returned by :meth:`DigitalMultimeterProtocol.read_data` means "this driver cannot
report that value": the feature may exist and be controllable, but the current
reading is unknown, so the caller must not substitute zero or ``False``.

Classes:
    DigitalMultimeterProtocol: The runtime-checkable protocol every digital
        multimeter driver satisfies.
"""

from __future__ import annotations

from typing import ClassVar, Protocol, runtime_checkable

from .capabilities import (
    DmmCapabilities,
    InputImpedance,
    MeasurementFunction,
    RangeSelector,
    Rate,
)
from .data import DmmState, Identity, Reading
from .errors import ScpiError


@runtime_checkable
class DigitalMultimeterProtocol(Protocol):
    """
    Contract implemented by every digital multimeter driver.

    The core methods are mandatory. Every optional accessor raises
    ``NotImplementedError`` by default and is advertised through
    :attr:`capabilities`; callers must consult the capability set before
    invoking one. Every I/O method is a coroutine; the convenience properties
    are synchronous.

    Attributes:
        capabilities: What this meter can do, grouped by function. A driver
            declares it as a class attribute, so the whole capability set is
            known before an instance connects to hardware.
    """

    capabilities: ClassVar[DmmCapabilities]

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
        """Whether a fixed range can be selected.

        A driver advertises fixed ranges through
        ``capabilities.measurement.ranges``; a meter whose driver enumerates no
        range table reports no settable range even when it has an auto-range
        switch.
        """
        return any(self.capabilities.measurement.ranges.values())

    @property
    def can_set_rate(self) -> bool:
        """Whether the integration rate can be written."""
        return self.capabilities.measurement.rate.write

    async def connect(self) -> bool | None:
        """Open the transport and optionally verify the model.

        Returns:
            bool | None: ``None`` when the driver cannot verify the model,
            ``True`` when the connected meter matches, ``False`` when the
            transport opened but the meter answered as a different model.

        Raises:
            TransportError: The transport could not be opened.
        """
        raise NotImplementedError(f"{type(self).__name__} must implement connect()")

    async def close(self) -> None:
        """Close the transport to the meter."""
        raise NotImplementedError(f"{type(self).__name__} must implement close()")

    async def read_data(self) -> DmmState:
        """
        Read the selected function, range and switches.

        Returns:
            DmmState: The current snapshot. A field is ``None`` when the driver
            cannot report it.
        """
        raise NotImplementedError(f"{type(self).__name__} must implement read_data()")

    async def measure(self, function: MeasurementFunction | None = None) -> Reading:
        """
        Take one measurement.

        Args:
            function: The function to measure, or ``None`` for the currently
                selected function. A driver may leave the selected function
                changed after measuring another one.

        Returns:
            Reading: The value, its unit and the overload flag. A field is
            ``None`` when the driver cannot report it.
        """
        raise NotImplementedError(f"{type(self).__name__} must implement measure()")

    async def identify(self) -> Identity:
        """
        Read the meter identity.

        Returns:
            Identity: The vendor, model, serial and firmware strings.

        Raises:
            NotImplementedError: ``capabilities.identity`` denies reading.
        """
        raise NotImplementedError(f"{type(self).__name__} must implement identify()")

    async def read_errors(self) -> tuple[ScpiError, ...]:
        """
        Drain the device error queue.

        Returns:
            tuple[ScpiError, ...]: The pending errors in the order the meter
            reports them, or ``()`` when the queue is empty.

        Raises:
            NotImplementedError: ``capabilities.error_queue`` denies reading.
        """
        raise NotImplementedError(f"{type(self).__name__} must implement read_errors()")

    async def reset(self) -> None:
        """Return the meter to its power-on defaults."""
        raise NotImplementedError(f"{type(self).__name__} must implement reset()")

    async def recover(self) -> None:
        """Restore the meter and the transport after a failed transfer.

        A driver clears the error queue, resets the instrument output and
        discards any in-flight response so the next command starts a new
        request/response pair.
        """
        raise NotImplementedError(f"{type(self).__name__} must implement recover()")

    async def get_function(self) -> MeasurementFunction:
        """
        Read the selected measurement function.

        Returns:
            MeasurementFunction: The function the meter currently measures.

        Raises:
            NotImplementedError: ``capabilities.measurement.functions`` is empty.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not implement get_function(); "
            "capability: measurement.functions"
        )

    async def set_function(self, function: MeasurementFunction) -> None:
        """
        Select a measurement function.

        Args:
            function: The function to select, normally one of
                ``capabilities.measurement.functions``.

        Raises:
            NotImplementedError: ``capabilities.measurement.functions`` is empty.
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
                selected function.

        Returns:
            int: The device range index.

        Raises:
            NotImplementedError: ``capabilities.measurement.ranges`` has no
                table for the queried function.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not implement get_range(); "
            "capability: measurement.ranges"
        )

    async def set_range(
        self,
        selector: int | RangeSelector,
        function: MeasurementFunction | None = None,
    ) -> None:
        """
        Select a fixed range or delegate the choice to the meter.

        Args:
            selector: A device range index, or a :class:`RangeSelector` sentinel.
                A fixed range normally switches auto-range off first.
            function: The function to configure, or ``None`` for the currently
                selected function.

        Raises:
            NotImplementedError: ``capabilities.measurement.ranges`` has no
                table for the configured function.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not implement set_range(); "
            "capability: measurement.ranges"
        )

    async def set_auto_range(self, enabled: bool) -> None:
        """
        Switch auto-range on or off.

        Args:
            enabled: Whether the meter should pick the range itself.

        Raises:
            NotImplementedError: ``capabilities.measurement.auto_range.write``
                is false.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not implement set_auto_range(); "
            "capability: measurement.auto_range"
        )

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
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not implement get_rate(); "
            "capability: measurement.rate"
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
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not implement set_rate(); "
            "capability: measurement.rate"
        )

    async def get_input_impedance(self) -> InputImpedance:
        """
        Read the DC voltage input impedance.

        Returns:
            InputImpedance: The selected impedance.

        Raises:
            NotImplementedError: ``capabilities.input_impedance.access.read`` is
                false.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not implement get_input_impedance(); "
            "capability: input_impedance"
        )

    async def set_input_impedance(self, impedance: InputImpedance) -> None:
        """
        Set the DC voltage input impedance.

        Args:
            impedance: The impedance to select, normally one of
                ``capabilities.input_impedance.options``.

        Raises:
            NotImplementedError: ``capabilities.input_impedance.access.write``
                is false.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not implement set_input_impedance(); "
            "capability: input_impedance"
        )
