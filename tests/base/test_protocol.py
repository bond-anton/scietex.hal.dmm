"""Tests for the ``DigitalMultimeterProtocol`` contract."""

import pytest

try:
    from src.scietex.hal.dmm.base import (
        Access,
        DigitalMultimeterProtocol,
        DmmCapabilities,
        DmmState,
        FunctionCapabilities,
        Identity,
        InputImpedance,
        InputImpedanceCapabilities,
        MeasurementFunction,
        Range,
        Rate,
        Reading,
        ScpiError,
    )
except ImportError:
    from scietex.hal.dmm.base import (
        Access,
        DigitalMultimeterProtocol,
        DmmCapabilities,
        DmmState,
        FunctionCapabilities,
        Identity,
        InputImpedance,
        InputImpedanceCapabilities,
        MeasurementFunction,
        Range,
        Rate,
        Reading,
        ScpiError,
    )


class MinimalMeter(DigitalMultimeterProtocol):
    """Implements the mandatory methods; optional accessors keep the defaults."""

    capabilities = DmmCapabilities()

    async def connect(self) -> bool | None:
        return None

    async def close(self) -> None: ...

    async def read_data(self) -> DmmState:
        return DmmState()

    async def measure(self, function: MeasurementFunction | None = None) -> Reading:
        return Reading(function=function)

    async def identify(self) -> Identity:
        return Identity(vendor="RIGOL", model="DM3058E", serial="SN", firmware="FW")

    async def read_errors(self) -> tuple[ScpiError, ...]:
        return ()

    async def reset(self) -> None: ...

    async def recover(self) -> None: ...


class CapableMeter(MinimalMeter):
    """Advertises ranges, rate and input impedance."""

    capabilities = DmmCapabilities(
        measurement=FunctionCapabilities(
            functions=(MeasurementFunction.DCV,),
            ranges={
                MeasurementFunction.DCV: (
                    Range(index=0, full_scale=0.2, unit="V", label="200 mV"),
                ),
            },
            rate=Access(read=True, write=True),
            auto_range=Access(read=True, write=True),
        ),
        input_impedance=InputImpedanceCapabilities(
            access=Access(read=True, write=True),
            options=(InputImpedance.MEG10, InputImpedance.GIG10),
        ),
    )


def test_minimal_subclass_satisfies_protocol() -> None:
    """A class inheriting the protocol and implementing the core methods passes."""
    assert isinstance(MinimalMeter(), DigitalMultimeterProtocol)


def test_plain_object_does_not_satisfy_protocol() -> None:
    """The runtime check rejects an object without the contract members."""
    assert not isinstance(object(), DigitalMultimeterProtocol)


@pytest.mark.parametrize(
    "property_name",
    [
        "supports_auto_range",
        "supports_input_impedance",
        "can_set_range",
        "can_set_rate",
    ],
)
def test_default_capabilities_report_no_control(property_name) -> None:
    """With no advertised capability every convenience property is false."""
    assert getattr(MinimalMeter(), property_name) is False


@pytest.mark.parametrize(
    "property_name",
    [
        "supports_auto_range",
        "supports_input_impedance",
        "can_set_range",
        "can_set_rate",
    ],
)
def test_capable_meter_reports_its_controls(property_name) -> None:
    """Advertised directions make every convenience property true."""
    assert getattr(CapableMeter(), property_name) is True


def test_fixed_range_requires_an_advertised_table() -> None:
    """A function without a range table does not make ranges settable."""

    class FunctionOnlyMeter(MinimalMeter):
        capabilities = DmmCapabilities(
            measurement=FunctionCapabilities(
                functions=(MeasurementFunction.DCV,),
                auto_range=Access(read=True, write=True),
            ),
        )

    meter = FunctionOnlyMeter()

    assert meter.supports_auto_range is True
    assert meter.can_set_range is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method_name", "args"),
    [
        ("get_function", ()),
        ("set_function", (MeasurementFunction.DCV,)),
        ("get_range", ()),
        ("set_range", (0,)),
        ("set_auto_range", (True,)),
        ("get_rate", ()),
        ("set_rate", (Rate.FAST,)),
        ("get_input_impedance", ()),
        ("set_input_impedance", (InputImpedance.MEG10,)),
    ],
)
async def test_optional_accessor_raises_not_implemented(method_name, args) -> None:
    """An unimplemented optional accessor names itself in the error."""
    meter = MinimalMeter()

    with pytest.raises(NotImplementedError, match=method_name):
        await getattr(meter, method_name)(*args)


@pytest.mark.asyncio
async def test_optional_accessor_names_its_capability() -> None:
    """The error points at the capability group the caller should consult."""
    meter = MinimalMeter()

    with pytest.raises(NotImplementedError, match="capability: measurement.rate"):
        await meter.set_rate(Rate.SLOW)
