"""RIGOL DM3058E digital multimeter driver.

:class:`DM3058E` binds the generic :class:`~scietex.hal.dmm.rigol.dm3000.driver.DM3000`
driver to the verified feature set of the 5.5-digit DM3058E: all eleven functions,
the manual range tables, a readable and settable integration rate, a write-only
auto-range switch and the write-only DC input impedance switch.

The DM3058E cannot read the auto-range mode or the selected input impedance back,
so both accessors advertise writing only and :meth:`DM3058E.read_data` leaves the
matching snapshot fields ``None``.

Classes:
    DM3058E: The DM3058E model driver.

Constants:
    DM3058E_CAPABILITIES: The verified capability set of the model.
"""

from __future__ import annotations

from typing import ClassVar, Final

from ...base.capabilities import (
    Access,
    DmmCapabilities,
    DmmSpecifications,
    FunctionCapabilities,
    InputImpedance,
    InputImpedanceCapabilities,
)
from .driver import DM3000
from .ranges import RANGES, measurable_functions

DM3058E_CAPABILITIES: Final[DmmCapabilities] = DmmCapabilities(
    measurement=FunctionCapabilities(
        functions=measurable_functions,
        ranges=RANGES,
        rate=Access(read=True, write=True),
        auto_range=Access(read=False, write=True),
    ),
    input_impedance=InputImpedanceCapabilities(
        access=Access(read=False, write=True),
        options=(InputImpedance.MEG10, InputImpedance.GIG10),
    ),
    identity=Access(read=True),
    error_queue=Access(read=True),
    command_set=Access(read=True, write=True),
    specifications=DmmSpecifications(
        digits=5.5,
        max_dcv_v=1000.0,
        max_acv_v=750.0,
        max_current_a=10.0,
        max_resistance_ohm=100e6,
        best_dcv_resolution_v=100e-9,
        continuity_max_ohm=2000.0,
        diode_max_v=2.0,
    ),
)
"""The verified capability set of the DM3058E."""


class DM3058E(DM3000):
    """The RIGOL DM3058E 5.5-digit digital multimeter."""

    MODEL: ClassVar[str] = "DM3058E"
    capabilities: ClassVar[DmmCapabilities] = DM3058E_CAPABILITIES
