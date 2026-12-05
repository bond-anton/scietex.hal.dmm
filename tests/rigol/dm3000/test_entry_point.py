"""Tests that the DM3058E is advertised through real entry point metadata.

The registry reads drivers from the installed distribution's metadata, not from
the source tree, so these tests exercise the discovery path a consumer sees.
They are skipped only when the distribution itself is absent, which is the case
when the package is merely on ``PYTHONPATH``; a distribution that is installed
but missing the entry point is a real failure.
"""

import importlib.metadata

import pytest

try:
    from src.scietex.hal.dmm.registry import discover_drivers, resolve_driver
    from src.scietex.hal.dmm.rigol.dm3000 import DM3058E
except ImportError:
    from scietex.hal.dmm.registry import discover_drivers, resolve_driver
    from scietex.hal.dmm.rigol.dm3000 import DM3058E


def _distribution_is_installed() -> bool:
    """Return whether the package's distribution metadata can be read."""
    try:
        importlib.metadata.distribution("scietex.hal.dmm")
    except importlib.metadata.PackageNotFoundError:
        return False
    return True


if not _distribution_is_installed():
    pytest.skip(
        "scietex.hal.dmm distribution metadata is absent; entry points cannot "
        "be discovered from a source-only checkout",
        allow_module_level=True,
    )


def test_resolve_driver_returns_the_dm3058e_class() -> None:
    """The advertised name resolves to the real model class."""
    assert resolve_driver("rigol_dm3058e") is DM3058E


def test_discovery_lists_the_dm3058e_entry_point() -> None:
    """Discovery maps the entry point name to the same class object."""
    drivers = discover_drivers()

    assert "rigol_dm3058e" in drivers
    assert drivers["rigol_dm3058e"] is DM3058E
