"""Digital multimeter driver registry.

Drivers are advertised through the ``scietex.hal.dmm.drivers`` entry point group
declared in this package's ``pyproject.toml``. Consumers resolve a driver by its
entry point name rather than by a dotted class path, so the stored identifier
stays stable when modules move.

Entry points are read from installed distribution metadata. A driver added to the
source tree only appears after the package is reinstalled. One distribution that
fails to load must not hide the drivers that do, so an entry point that raises or
resolves to something other than a class is skipped.
"""

from __future__ import annotations

from importlib import metadata
from typing import Final, cast

from .base.protocol import DigitalMultimeterProtocol

ENTRY_POINT_GROUP: Final = "scietex.hal.dmm.drivers"


def discover_drivers() -> dict[str, type[DigitalMultimeterProtocol]]:
    """
    Map every advertised driver's entry point name to its class.

    An entry point whose ``load()`` raises is skipped, and so is one that
    resolves to something other than a class: a broken optional driver must not
    make the remaining drivers undiscoverable.

    Returns:
        dict[str, type[DigitalMultimeterProtocol]]: Entry point name to driver
        class, sorted by name.
    """
    discovered: dict[str, type[DigitalMultimeterProtocol]] = {}
    for entry_point in metadata.entry_points(group=ENTRY_POINT_GROUP):
        try:
            driver = entry_point.load()
        except Exception:
            # A missing dependency in one driver distribution is not a reason to
            # hide every other driver; the caller sees only the ones that load.
            continue
        if not isinstance(driver, type):
            continue
        discovered[entry_point.name] = cast(type[DigitalMultimeterProtocol], driver)
    return dict(sorted(discovered.items()))


def resolve_driver(name: str) -> type[DigitalMultimeterProtocol]:
    """
    Resolve a single driver by entry point name.

    Args:
        name: Entry point name, such as ``"rigol_dm3058e"``.

    Returns:
        type[DigitalMultimeterProtocol]: The driver class.

    Raises:
        KeyError: If no advertised driver carries that name. The message lists
            the names that are available.
    """
    drivers = discover_drivers()
    if name in drivers:
        return drivers[name]
    available = ", ".join(drivers) or "none"
    raise KeyError(
        f"Unknown digital multimeter driver {name!r}: not advertised under "
        f"{ENTRY_POINT_GROUP!r}; available: {available}"
    )
