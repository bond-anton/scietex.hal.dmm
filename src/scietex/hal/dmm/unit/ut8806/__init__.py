"""UNI-T UT8806E-family digital multimeter driver.

Modules:
    dialect: The pure UT8806E SCPI builders and parsers.
    driver: The generic UT8806 driver.
    ut8806e: The UT8806E model driver and its capability set.
    ranges: The fixed range tables.

Exports:
    UT8806: The generic UNI-T UT8806E-family driver.
    UT8806Dialect: The UT8806E command vocabulary.
    UT8806E: The UT8806E model driver.
    UT8806E_CAPABILITIES: The verified capability set of the UT8806E.
    OVERLOAD_THRESHOLD: The magnitude the device reports as an overload.
    RANGES: The range table of every ranged measurement function.
    measurable_functions: The functions the family can select.
    range_for_full_scale: One range of a function by its full-scale value.
    range_for_index: One range of a function by its device index.
    ranges_for: The range table of one function.
    unit_for: The unit a function measures in.
"""

from __future__ import annotations

from .dialect import UT8806Dialect
from .driver import UT8806
from .ranges import (
    OVERLOAD_THRESHOLD,
    RANGES,
    measurable_functions,
    range_for_full_scale,
    range_for_index,
    ranges_for,
    unit_for,
)
from .ut8806e import UT8806E, UT8806E_CAPABILITIES

__all__ = [
    "UT8806",
    "UT8806Dialect",
    "UT8806E",
    "UT8806E_CAPABILITIES",
    "OVERLOAD_THRESHOLD",
    "RANGES",
    "measurable_functions",
    "range_for_full_scale",
    "range_for_index",
    "ranges_for",
    "unit_for",
]
