"""
Digital multimeter capability model.

A meter advertises what it can do through a single :class:`DmmCapabilities`
value, grouped by function rather than by method name. A driver maps its own SCPI
vocabulary onto these groups, so a caller can ask whether a measurement function
is supported and which ranges it accepts without knowing the instrument's command
set.

Every group defaults to "unsupported": :class:`Access` is falsy, option tuples
are empty and range tables are absent. A driver declares only what it implements,
and the driver contract derives its ``supports_*`` and ``can_*`` properties from
these values. A capability answers whether a feature exists; it does not answer
whether the feature is currently on.

The groups are frozen dataclasses, so a driver declares them once as a class
attribute and callers cannot mutate them. Range tables are not validated here:
the protocol layer and the driver decide which range indices are legal for which
model.

Classes:
    MeasurementFunction: The measurement functions a meter can select.
    Rate: The integration rate the meter applies to one reading.
    RangeSelector: The range selection sentinels accepted by a command.
    CommandSet: The SCPI dialect a meter speaks.
    InputImpedance: The selectable DC voltage input impedance.
    Range: One fixed measurement range.
    Access: Whether a setting can be read and whether it can be written.
    FunctionCapabilities: The supported functions and their range tables.
    InputImpedanceCapabilities: The input impedance switch and its options.
    DmmSpecifications: Static limit data for one model.
    DmmCapabilities: The complete capability set for one meter.

Constants:
    RATE_READINGS_PER_SECOND: Readings per second for each integration rate.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Final


class MeasurementFunction(str, Enum):
    """The measurement functions a meter can select.

    The member value is the short SCPI spelling a driver sends on the wire. It
    doubles as the serialised form because the class inherits from ``str``.
    """

    DCV = "VOLT:DC"
    ACV = "VOLT:AC"
    DCI = "CURR:DC"
    ACI = "CURR:AC"
    RES2W = "RES"
    RES4W = "FRES"
    FREQ = "FREQ"
    PERIOD = "PER"
    CAP = "CAP"
    CONT = "CONT"
    DIODE = "DIODe"


class Rate(str, Enum):
    """The integration rate the meter applies to one reading.

    A faster rate returns more readings per second at the cost of noise
    rejection. The member value is the SCPI spelling of the rate.
    """

    FAST = "F"
    MEDIUM = "M"
    SLOW = "S"


RATE_READINGS_PER_SECOND: Final[Mapping[Rate, float]] = {
    Rate.FAST: 123.0,
    Rate.MEDIUM: 20.0,
    Rate.SLOW: 2.5,
}
"""Readings per second the meter sustains at each integration rate."""


class RangeSelector(str, Enum):
    """The range selection sentinels accepted by a range command.

    A numeric range selector picks a fixed range by index; these sentinels
    delegate the choice to the meter. The member value is the SCPI spelling a
    driver sends.
    """

    MIN = "MIN"
    MAX = "MAX"
    DEF = "DEF"


class CommandSet(str, Enum):
    """The SCPI dialect a meter speaks.

    The dialects share the measurement mnemonics but differ in setup, trigger and
    error-queue syntax. The member value is the documented dialect name.
    """

    RIGOL = "RIGOL"
    AGILENT = "AGILENT"
    FLUKE = "FLUKE"


class InputImpedance(str, Enum):
    """The selectable DC voltage input impedance.

    The member value is the SCPI spelling: ten megohm is the usual default, ten
    gigohm reduces the load on high-impedance sources. The setting applies to DC
    voltage only.
    """

    MEG10 = "10M"
    GIG10 = "10G"


@dataclass(frozen=True, slots=True)
class Range:
    """
    One fixed measurement range.

    Attributes:
        index: The device range index the meter accepts in a range command. It
            is the driver's index, not a position in the capability table.
        full_scale: The largest magnitude the range measures, in ``unit``.
        unit: The unit of ``full_scale``: ``"V"``, ``"A"``, ``"OHM"``, ``"F"``,
            ``"HZ"`` or ``"S"``.
        label: A human-readable label, such as ``"200 mV"``.
    """

    index: int
    full_scale: float
    unit: str
    label: str


@dataclass(frozen=True, slots=True)
class Access:
    """
    Whether a setting can be read and whether it can be written.

    Attributes:
        read: Whether the current value can be read back.
        write: Whether the value can be set.
    """

    read: bool = False
    write: bool = False

    def __bool__(self) -> bool:
        """Return whether the setting is supported in either direction."""
        return self.read or self.write


@dataclass(frozen=True, slots=True)
class FunctionCapabilities:
    """
    The supported measurement functions and their range tables.

    Attributes:
        functions: The measurement functions the meter can select. An empty tuple
            means no measurement function is supported.
        ranges: Fixed ranges per function, in the meter's own order. A function
            absent from the mapping has no range table, which means the driver
            does not enumerate its ranges; it does **not** mean the function is
            unsupported.
        rate: Whether the integration rate can be read and set.
        auto_range: Whether the auto-range switch can be read and set.
    """

    functions: tuple[MeasurementFunction, ...] = ()
    ranges: Mapping[MeasurementFunction, tuple[Range, ...]] = field(
        default_factory=dict
    )
    rate: Access = field(default_factory=Access)
    auto_range: Access = field(default_factory=Access)

    def supports(self, function: MeasurementFunction) -> bool:
        """
        Return whether ``function`` is selectable.

        Args:
            function: The measurement function to test.

        Returns:
            bool: ``True`` when ``function`` appears in :attr:`functions`.
        """
        return function in self.functions

    def ranges_for(self, function: MeasurementFunction) -> tuple[Range, ...]:
        """
        Return the fixed ranges of ``function``.

        Args:
            function: The measurement function to look up.

        Returns:
            tuple[Range, ...]: The range table, or ``()`` when the driver does
            not enumerate ranges for that function. A missing table is not an
            error.
        """
        return self.ranges.get(function, ())

    def range_for_index(
        self, function: MeasurementFunction, index: int
    ) -> Range | None:
        """
        Look up one range of ``function`` by its device index.

        Args:
            function: The measurement function to look up.
            index: The device range index to find.

        Returns:
            Range | None: The matching range, or ``None`` when the function has
            no table or the table holds no range with that index.
        """
        return next(
            (item for item in self.ranges_for(function) if item.index == index),
            None,
        )


@dataclass(frozen=True, slots=True)
class InputImpedanceCapabilities:
    """
    The DC voltage input impedance switch and its options.

    Attributes:
        access: Whether the impedance can be read and set.
        options: The impedances the meter accepts. An empty tuple means the
            driver does not enumerate the domain.
    """

    access: Access = field(default_factory=Access)
    options: tuple[InputImpedance, ...] = ()

    def __bool__(self) -> bool:
        """Return whether the impedance is supported in either direction."""
        return bool(self.access)


@dataclass(frozen=True, slots=True)
class DmmSpecifications:
    """
    Static limit data for one meter model.

    The values describe the instrument rather than its current state, so they
    live in the capability set and do not change while the meter runs.

    Attributes:
        digits: Display digits, where a half digit is counted as ``0.5``.
        max_dcv_v: Largest DC voltage magnitude the meter accepts, in V.
        max_acv_v: Largest AC voltage magnitude the meter accepts, in V.
        max_current_a: Largest current magnitude the meter accepts, in A.
        max_resistance_ohm: Largest resistance the meter measures, in ohm.
        best_dcv_resolution_v: Finest DC voltage resolution in V, or ``None``
            when the driver does not know it.
        continuity_max_ohm: Largest resistance the continuity function reports
            as continuous, in ohm, or ``None`` when the driver does not know it.
        diode_max_v: Largest forward drop the diode function measures, in V, or
            ``None`` when the driver does not know it.
    """

    digits: float = 5.5
    max_dcv_v: float = 1000.0
    max_acv_v: float = 750.0
    max_current_a: float = 10.0
    max_resistance_ohm: float = 100.0e6
    best_dcv_resolution_v: float | None = None
    continuity_max_ohm: float | None = None
    diode_max_v: float | None = None


@dataclass(frozen=True, slots=True)
class DmmCapabilities:
    """
    The complete capability set for one meter.

    Every group defaults to "unsupported", so a driver declares only what it
    implements. A feature that exists but is switched off stays truthy here; the
    on/off state belongs to the snapshot.

    Attributes:
        measurement: Supported functions, their ranges, the rate switch and the
            auto-range switch.
        input_impedance: The DC voltage input impedance switch and its options.
        identity: Whether the meter can be identified.
        error_queue: Whether the device error queue can be read.
        command_set: Whether the SCPI dialect can be read.
        specifications: Static limit data for the model.
    """

    measurement: FunctionCapabilities = field(default_factory=FunctionCapabilities)
    input_impedance: InputImpedanceCapabilities = field(
        default_factory=InputImpedanceCapabilities
    )
    identity: Access = field(default_factory=Access)
    error_queue: Access = field(default_factory=Access)
    command_set: Access = field(default_factory=Access)
    specifications: DmmSpecifications = field(default_factory=DmmSpecifications)
