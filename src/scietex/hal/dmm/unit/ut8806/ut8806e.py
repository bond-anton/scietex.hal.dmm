"""UNI-T UT8806E digital multimeter driver.

:class:`UT8806E` binds the generic
:class:`~scietex.hal.dmm.unit.ut8806.driver.UT8806` driver to the verified
feature set of the 6.5-digit UT8806E: all eleven functions, the manual range
tables, a readable and settable auto-range switch, and the error queue.

The device reports its model as ``UT8806`` in the ``*IDN?`` response, so
:attr:`UT8806E.MODEL` matches that field rather than the product name.

The UT8806E exposes NPLC rather than the protocol's F/M/S integration rate and
has no SCPI command for the DC input impedance, so both capabilities are
advertised as unsupported and the matching accessors raise
``NotImplementedError``.

Classes:
    UT8806E: The UT8806E model driver.

Constants:
    UT8806E_CAPABILITIES: The verified capability set of the model.
"""

from __future__ import annotations

from typing import ClassVar, Final

from ...base.capabilities import (
    Access,
    DmmCapabilities,
    DmmSpecifications,
    FunctionCapabilities,
    InputImpedanceCapabilities,
)
from .driver import UT8806
from .ranges import RANGES, measurable_functions

UT8806E_CAPABILITIES: Final[DmmCapabilities] = DmmCapabilities(
    measurement=FunctionCapabilities(
        functions=measurable_functions,
        ranges=RANGES,
        rate=Access(read=False, write=False),
        auto_range=Access(read=True, write=True),
    ),
    input_impedance=InputImpedanceCapabilities(),
    identity=Access(read=True),
    error_queue=Access(read=True),
    command_set=Access(read=False, write=False),
    specifications=DmmSpecifications(
        digits=6.5,
        max_dcv_v=1000.0,
        max_acv_v=750.0,
        max_current_a=10.0,
        max_resistance_ohm=100e6,
        best_dcv_resolution_v=None,
        continuity_max_ohm=None,
        diode_max_v=None,
    ),
)
"""The verified capability set of the UT8806E."""


class UT8806E(UT8806):
    """The UNI-T UT8806E 6.5-digit digital multimeter."""

    MODEL: ClassVar[str] = "UT8806"
    capabilities: ClassVar[DmmCapabilities] = UT8806E_CAPABILITIES
