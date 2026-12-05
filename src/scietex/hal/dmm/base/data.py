"""Digital multimeter data structures.

Three frozen ``msgspec`` structs carry what a meter reports:
:class:`Identity` is the model and firmware string set, :class:`DmmState` is the
selected function, range and switches, and :class:`Reading` is one measurement.

``None`` means "the driver cannot report this", never 0, 0.0 or False. A field
that is ``None`` has no known value at all, so a caller must check for ``None``
rather than treating a missing reading as a zero measurement or a missing switch
as switched off. A driver that does know the value reports it exactly, including
``False`` for a flag that is off and ``0.0`` for a genuine zero reading.

Unknown keyword arguments are rejected on construction, so a typo in a driver
fails at the call site instead of silently leaving a field at its default.

Classes:
    Identity: The vendor, model, serial and firmware strings of one meter.
    DmmState: The function, range and switches a meter currently reports.
    Reading: One measurement value with its unit and function.
"""

from __future__ import annotations

import msgspec

from .capabilities import CommandSet, InputImpedance, MeasurementFunction, Rate


class Identity(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """
    The identity of one meter.

    Attributes:
        vendor: The vendor string the meter reports.
        model: The model string the meter reports.
        serial: The serial number string the meter reports.
        firmware: The firmware revision string the meter reports.
        raw: The identity response exactly as received, or ``""`` when the
            driver did not keep it.
    """

    vendor: str
    model: str
    serial: str
    firmware: str
    raw: str = ""


class DmmState(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """
    A snapshot of the function, range and switches a meter reports.

    Each field is ``None`` when the driver cannot report it. ``None`` is not
    ``0``, not ``0.0`` and not ``False``: an unreported range index is unknown,
    not range zero, and an unreadable auto-range flag is unknown, not off.

    Attributes:
        function: The selected measurement function, or ``None`` when the driver
            cannot report it.
        range_index: The selected fixed range index, or ``None`` when the driver
            cannot report it. ``None`` is not range zero.
        auto_range: Whether auto-range is on, or ``None`` when the driver cannot
            report it. ``None`` is not ``False``.
        rate: The integration rate, or ``None`` when the driver cannot report it.
        input_impedance: The selected DC voltage input impedance, or ``None`` when
            the driver cannot report it.
        command_set: The SCPI dialect the meter speaks, or ``None`` when the
            driver cannot report it.
        trigger_source: The trigger source string as the meter spells it, or
            ``None`` when the driver cannot report it.
    """

    function: MeasurementFunction | None = None
    range_index: int | None = None
    auto_range: bool | None = None
    rate: Rate | None = None
    input_impedance: InputImpedance | None = None
    command_set: CommandSet | None = None
    trigger_source: str | None = None


class Reading(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """
    One measurement reported by the meter.

    Every field is ``None`` when the driver cannot report it. ``None`` is not
    ``0.0``: an unreadable value is unknown, not a zero measurement, and an
    unreadable overload flag is unknown, not clear.

    Attributes:
        value: The measured magnitude in :attr:`unit`, or ``None`` when the meter
            reported no numeric value. An overload reported as a numeric value
            keeps that value and sets :attr:`overload`.
        unit: The unit of :attr:`value`, or ``None`` when the driver cannot
            report it.
        function: The measurement function that produced the reading, or ``None``
            when the driver cannot report it.
        overload: Whether the meter reported an overload, or ``None`` when the
            driver cannot report it. ``None`` is not ``False``.
        raw: The response text exactly as received, or ``""`` when the driver did
            not keep it.
    """

    value: float | None = None
    unit: str | None = None
    function: MeasurementFunction | None = None
    overload: bool | None = None
    raw: str = ""
