# scietex.hal.dmm

Hardware abstraction layer for digital multimeters.

One driver contract ([`DigitalMultimeterProtocol`](src/scietex/hal/dmm/base/protocol.py)),
one transport-independent capability model, and vendor drivers behind an
entry-point registry. The first supported instrument is the RIGOL DM3058E over
USB-TMC, using the Linux kernel `usbtmc` driver directly with no VISA, no PyUSB
and no serial dependency.

## Supported instruments

| Model | Interface | Status |
|---|---|---|
| RIGOL DM3058E | USB-TMC (`/dev/usbtmcN`) | implemented |
| RIGOL DM3058 | GPIB / LAN / USB-TMC | planned, shares the DM3000 dialect |
| RIGOL DM3068 | GPIB / LAN / USB-TMC | planned, shares the DM3000 dialect |

## Scope

Implemented:

- measurement: DCV, ACV, DCI, ACI, 2-wire and 4-wire resistance, frequency,
  period, capacitance, continuity, diode
- configuration: function select, fixed range by index (`MIN`/`MAX`/`DEF`
  accepted), auto/manual ranging, rate F/M/S, DC input impedance 10 MΩ / 10 GΩ
  where the meter accepts it
- instrument identity, error-queue drain, `*RST`, `*CLS`, transport recovery

Not implemented (v1):

- buffered/burst acquisition, `CALCulate` math, dB/dBm, relative (REL), limit
  compare, display text
- RS-232, LAN and GPIB transports
- the AGILENT and FLUKE command dialects

A driver never substitutes a value. An unreportable field is `None`; an
unsupported operation raises `NotImplementedError` and is advertised as absent
in `capabilities`. `None` never means zero.

## Install

```sh
pip install scietex.hal.dmm
```

Requires Python 3.10+. The only runtime dependency is `msgspec`.

## Hardware access

The device node is root-owned by default; install a udev rule rather than
running as root. See [docs/usbtmc-device.md](docs/usbtmc-device.md) for the rule,
the kernel-timeout trap and the re-enumeration recovery drill.

```sh
lsusb | grep -i rigol        # 1ab1:09c4 Rigol Technologies DM3000 SERIES
ls -l /dev/usbtmc0
```

## Usage

```python
import asyncio

from scietex.hal.dmm.base import MeasurementFunction, Rate
from scietex.hal.dmm.rigol.dm3000 import DM3058E
from scietex.hal.dmm.transport import UsbtmcDevice


async def main() -> None:
    dmm = DM3058E(UsbtmcDevice("/dev/usbtmc0"))
    if await dmm.connect() is not True:
        raise SystemExit("device did not identify as a DM3058E")
    try:
        print(await dmm.identify())
        await dmm.set_function(MeasurementFunction.DCV)
        await dmm.set_range(2)                 # 20 V
        await dmm.set_rate(Rate.SLOW)          # 2.5 rdg/s, 5.5 digits
        reading = await dmm.measure()
        print(reading.value, reading.unit, reading.overload)
        print("errors:", await dmm.read_errors())
    finally:
        await dmm.close()


asyncio.run(main())
```

Drivers are also discoverable through the `scietex.hal.dmm.drivers` entry-point
group:

```python
from scietex.hal.dmm import resolve_driver

driver = resolve_driver("rigol_dm3058e")
```

For high-rate polling, select the function once and call `measure()` with no
argument: `measure(function)` sends the function selection and an error-queue
drain before reading, which costs roughly four times a bare measurement query.

## Capabilities

`DM3058E.capabilities` is a frozen dataclass known before the device is opened:

```python
from scietex.hal.dmm.rigol.dm3000 import DM3058E

caps = DM3058E.capabilities
caps.measurement.functions            # all 11 functions
caps.measurement.ranges_for(f)        # tuple[Range, ...] for function f
caps.measurement.auto_range           # write-only: the meter has no range-mode query
caps.input_impedance.options          # (MEG10, GIG10)
caps.measurement.rate.read            # True; the reply is FAST/MEDIUM/SLOW
```

Check `caps` before calling an optional accessor instead of catching
`NotImplementedError`.

## Documentation

- [docs/rigol-dm3058e-scpi.md](docs/rigol-dm3058e-scpi.md) — SCPI reference
  extracted from the vendor manuals and verified against the instrument: range
  tables, rates, accuracy, error model, gotchas for driver authors
- [docs/usbtmc-device.md](docs/usbtmc-device.md) — device node, permissions,
  timeout behaviour, recovery procedure

## Testing

```sh
pytest                      # offline: fakes and pty-backed transport tests
RUN_HARDWARE_TESTS=1 pytest -m hardware   # against a connected DM3058E
```

Set `DMM_USBTMC_DEVICE` to point at a node other than `/dev/usbtmc0`.

## License

MIT.
