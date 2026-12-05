"""RIGOL DM3000-family digital multimeter driver.

Modules:
    dialect: The pure RIGOL SCPI builders and parsers.
    driver: The generic DM3000 driver.
    dm3058e: The DM3058E model driver and its capability set.
    ranges: The fixed range tables.

Exports:
    DM3000: The generic RIGOL DM3000-family driver.
    DM3000Dialect: The RIGOL command vocabulary.
    DM3058E: The DM3058E model driver.
    DM3058E_CAPABILITIES: The verified capability set of the DM3058E.
    OVERLOAD_THRESHOLD: The magnitude the device reports as an overload.
    RANGES: The range table of every ranged measurement function.
    measurable_functions: The functions the family can select.
    range_for_index: One range of a function by its device index.
    ranges_for: The range table of one function.
    unit_for: The unit a function measures in.
"""

from __future__ import annotations

from .dialect import DM3000Dialect
from .dm3058e import DM3058E, DM3058E_CAPABILITIES
from .driver import DM3000
from .ranges import (
    OVERLOAD_THRESHOLD,
    RANGES,
    measurable_functions,
    range_for_index,
    ranges_for,
    unit_for,
)

__all__ = [
    "DM3000",
    "DM3000Dialect",
    "DM3058E",
    "DM3058E_CAPABILITIES",
    "OVERLOAD_THRESHOLD",
    "RANGES",
    "measurable_functions",
    "range_for_index",
    "ranges_for",
    "unit_for",
]
