"""Shared pytest configuration for the digital multimeter tests.

Every test module imports the package through ``src`` when pytest runs from a
source checkout and falls back to the installed distribution otherwise. The shim
lives in each module because the import has to happen before collection:

    try:
        from src.scietex.hal.dmm... import ...
    except ImportError:
        from scietex.hal.dmm... import ...

The ``hardware`` marker is deselected unless ``RUN_HARDWARE_TESTS=1`` is set, so
a checkout without a connected meter still reports a clean run.
"""

import os

import pytest


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Deselect hardware tests unless the operator opted in."""
    if os.environ.get("RUN_HARDWARE_TESTS") == "1":
        return
    kept = [item for item in items if "hardware" not in item.keywords]
    deselected = [item for item in items if "hardware" in item.keywords]
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = kept


@pytest.fixture(scope="session")
def usbtmc_path() -> str:
    """Return the USBTMC node the hardware tests drive."""
    return os.environ.get("DMM_USBTMC_DEVICE", "/dev/usbtmc0")


@pytest.fixture(scope="session")
def serial_path() -> str:
    """Return the serial node the hardware tests drive."""
    return os.environ.get("DMM_SERIAL_DEVICE", "/dev/ttyUSB0")


@pytest.fixture(scope="session")
def tcp_host() -> str:
    """Return the host the TCP hardware tests connect to."""
    return os.environ.get("DMM_TCP_HOST", "192.168.10.5")


@pytest.fixture(scope="session")
def tcp_port() -> int:
    """Return the SCPI raw-socket port the TCP hardware tests connect to."""
    return int(os.environ.get("DMM_TCP_PORT", "5025"))


@pytest.fixture(scope="session")
def vxi11_host() -> str:
    """Return the host the VXI-11 hardware tests connect to."""
    return os.environ.get("DMM_VXI11_HOST", "192.168.10.5")


@pytest.fixture(scope="session")
def vxi11_device() -> str:
    """Return the VXI-11 device name the hardware tests open."""
    return os.environ.get("DMM_VXI11_DEVICE", "inst0")


@pytest.fixture(scope="session")
def hidraw_path() -> str:
    """Return the CH9329 hidraw node the UT161E hardware tests drive."""
    override = os.environ.get("DMM_HIDRAW_DEVICE")
    if override:
        return override
    try:
        from src.scietex.hal.dmm.transport.hidraw import find_hidraw  # noqa: PLC0415
    except ImportError:
        from scietex.hal.dmm.transport.hidraw import find_hidraw  # noqa: PLC0415
    path = find_hidraw(0x1A86, 0xE429)
    if path is None:
        pytest.skip("no CH9329 hidraw node found; set DMM_HIDRAW_DEVICE")
    return path
