"""UNI-T UT161E digital multimeter driver.

:class:`UT161E` binds the generic
:class:`~scietex.hal.dmm.unit.ut161.driver.UT161` driver to the verified feature
set of the 22,000-count UT161E: a read-only identity, manual and auto-range
selection on the dialed function, and no function or integration-rate control.

The meter's function is a physical rotary dial, so no function is advertised
and ``get_function``/``set_function`` raise. Range selection is advertised
through the coarse per-function tables below, which exist so a caller can see
that manual ranging is supported; :meth:`UT161E.set_range` validates the actual
index against the live mode's exact table, including the mV, µA and mA rungs the
coarse map cannot express.

Classes:
    UT161E: The UT161E model driver.

Constants:
    UT161E_CAPABILITIES: The verified capability set of the model.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import ClassVar, Final

from ...base.capabilities import (
    Access,
    DmmCapabilities,
    DmmSpecifications,
    FunctionCapabilities,
    MeasurementFunction,
    Range,
)
from .codes import RANGES_BY_MODE
from .driver import UT161

_RANGE_TABLES: Final[Mapping[MeasurementFunction, tuple[Range, ...]]] = {
    MeasurementFunction.ACV: RANGES_BY_MODE[0x00],
    MeasurementFunction.DCV: RANGES_BY_MODE[0x02],
    MeasurementFunction.DCI: RANGES_BY_MODE[0x10],
    MeasurementFunction.ACI: RANGES_BY_MODE[0x11],
    MeasurementFunction.RES2W: RANGES_BY_MODE[0x06],
    MeasurementFunction.FREQ: RANGES_BY_MODE[0x04],
    MeasurementFunction.CAP: RANGES_BY_MODE[0x09],
    MeasurementFunction.CONT: RANGES_BY_MODE[0x07],
    MeasurementFunction.DIODE: RANGES_BY_MODE[0x08],
}
"""Coarse per-function range tables, one representative sub-mode per function.

Current and resistance are dialed as separate sub-modes with their own index
spaces, so this map names one representative table per function and is used
only for capability introspection; :meth:`UT161E.set_range` validates against
the live mode instead.
"""

UT161E_CAPABILITIES: Final[DmmCapabilities] = DmmCapabilities(
    measurement=FunctionCapabilities(
        functions=(),
        ranges=_RANGE_TABLES,
        auto_range=Access(read=True, write=True),
    ),
    identity=Access(read=True),
    specifications=DmmSpecifications(
        digits=4.5,
        max_dcv_v=1000.0,
        max_acv_v=1000.0,
        max_current_a=20.0,
        max_resistance_ohm=220e6,
        best_dcv_resolution_v=1e-5,
        continuity_max_ohm=None,
        diode_max_v=2.2,
    ),
)
"""The verified capability set of the UT161E."""


class UT161E(UT161):
    """The UNI-T UT161E 22,000-count digital multimeter."""

    MODEL: ClassVar[str] = "UT161E"
    capabilities: ClassVar[DmmCapabilities] = UT161E_CAPABILITIES
