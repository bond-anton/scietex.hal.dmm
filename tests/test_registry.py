"""Tests for the driver entry point registry."""

import re

import pytest

try:
    from src.scietex.hal.dmm.base import DmmCapabilities
    from src.scietex.hal.dmm.registry import (
        ENTRY_POINT_GROUP,
        discover_drivers,
        resolve_driver,
    )
except ImportError:
    from scietex.hal.dmm.base import DmmCapabilities
    from scietex.hal.dmm.registry import (
        ENTRY_POINT_GROUP,
        discover_drivers,
        resolve_driver,
    )


class StubMeter:
    """A loadable class the fake entry points can resolve to."""

    capabilities = DmmCapabilities()


class OtherStubMeter:
    """A second loadable class, to prove both names are kept."""

    capabilities = DmmCapabilities()


class FakeEntryPoint:
    """Minimal stand-in for ``importlib.metadata.EntryPoint``."""

    def __init__(self, name, target):
        self.name = name
        self._target = target

    def load(self):
        if isinstance(self._target, BaseException):
            raise self._target
        return self._target


def _install_fake(monkeypatch, entries):
    """Replace ``importlib.metadata.entry_points`` with a group-filtering fake."""

    def fake_entry_points(*, group):
        assert group == ENTRY_POINT_GROUP
        return entries

    monkeypatch.setattr("importlib.metadata.entry_points", fake_entry_points)


def test_entry_point_group_name():
    """The group name is the documented constant."""
    assert ENTRY_POINT_GROUP == "scietex.hal.dmm.drivers"


def test_discover_drivers_maps_names_to_classes(monkeypatch):
    """Discovery returns every advertised driver, sorted by entry point name."""
    _install_fake(
        monkeypatch,
        [
            FakeEntryPoint("zeta_meter", OtherStubMeter),
            FakeEntryPoint("alpha_meter", StubMeter),
        ],
    )

    drivers = discover_drivers()

    assert list(drivers) == ["alpha_meter", "zeta_meter"]
    assert drivers["alpha_meter"] is StubMeter
    assert drivers["zeta_meter"] is OtherStubMeter


def test_broken_entry_point_does_not_abort_discovery(monkeypatch):
    """A driver whose import fails is skipped, not fatal for the rest."""
    _install_fake(
        monkeypatch,
        [
            FakeEntryPoint("broken_meter", ImportError("missing backend")),
            FakeEntryPoint("working_meter", StubMeter),
        ],
    )

    drivers = discover_drivers()

    assert list(drivers) == ["working_meter"]
    assert drivers["working_meter"] is StubMeter


def test_entry_point_that_is_not_a_class_is_skipped(monkeypatch):
    """A misdeclared entry point resolving to an object is ignored."""
    _install_fake(
        monkeypatch,
        [
            FakeEntryPoint("instance_meter", StubMeter()),
            FakeEntryPoint("working_meter", StubMeter),
        ],
    )

    assert discover_drivers() == {"working_meter": StubMeter}


def test_resolve_driver_returns_the_class(monkeypatch):
    """Resolving an advertised name returns its driver class."""
    _install_fake(monkeypatch, [FakeEntryPoint("alpha_meter", StubMeter)])

    assert resolve_driver("alpha_meter") is StubMeter


def test_resolve_unknown_driver_raises_with_available_names(monkeypatch):
    """An unknown name raises ``KeyError`` and lists what is advertised."""
    _install_fake(
        monkeypatch,
        [
            FakeEntryPoint("alpha_meter", StubMeter),
            FakeEntryPoint("zeta_meter", OtherStubMeter),
        ],
    )

    with pytest.raises(
        KeyError, match=re.escape("Unknown digital multimeter driver 'nope'")
    ) as excinfo:
        resolve_driver("nope")

    message = str(excinfo.value)
    assert ENTRY_POINT_GROUP in message
    assert "available: alpha_meter, zeta_meter" in message


def test_resolve_unknown_driver_reports_an_empty_registry(monkeypatch):
    """An empty registry names no available driver instead of an empty list."""
    _install_fake(monkeypatch, [])

    with pytest.raises(KeyError, match="available: none"):
        resolve_driver("nope")
