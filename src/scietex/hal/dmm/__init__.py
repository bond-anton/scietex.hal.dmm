"""Scietex digital multimeter HAL package.

A digital multimeter measures voltage, current, resistance, frequency,
capacitance, continuity and diode drop, one function at a time. This package
defines the capability model that tells a caller which of those functions, ranges
and switches a given meter supports, the frozen snapshots it reports, the
transport and driver contracts a concrete instrument implements, and the registry
that resolves a driver by name.
"""

from __future__ import annotations

from .version import __version__

__all__ = ["__version__"]
