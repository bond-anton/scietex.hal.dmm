"""The package version follows the documented three-part numeric scheme."""

import re

try:
    from src.scietex.hal.dmm import __version__
except ImportError:
    from scietex.hal.dmm import __version__


def test_version_is_three_numeric_parts() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", __version__) is not None
