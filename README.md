# scietex.hal.dmm

Hardware abstraction layer for digital multimeters.

One driver contract ([`DigitalMultimeterProtocol`](src/scietex/hal/dmm/base/protocol.py)),
one transport-independent capability model, and vendor drivers behind an
entry-point registry. Three instruments are supported: the RIGOL DM3058E over
USB-TMC through the Linux kernel `usbtmc` driver, the UNI-T UT161E over USB
HID through a CH9329 bridge, and the UNI-T UT8806E over USB-TMC or a serial
tty, all with no VISA, no PyUSB and no serial dependency.

## Supported instruments

| Model | Interface | Status |
|---|---|---|
| RIGOL DM3058E | USB-TMC (`/dev/usbtmcN`) | implemented |
| UNI-T UT161E | USB HID (CH9329, `/dev/hidrawN`) | implemented |
| UNI-T UT8806E | USB-TMC (`/dev/usbtmcN`), serial (`/dev/ttyUSB*`) or TCP (port 5025) | implemented |
| RIGOL DM3058 | GPIB / LAN / USB-TMC | planned, shares the DM3000 dialect |
| RIGOL DM3068 | GPIB / LAN / USB-TMC | planned, shares the DM3000 dialect |

## Scope

The DM3058E driver implements:

- measurement: DCV, ACV, DCI, ACI, 2-wire and 4-wire resistance, frequency,
  period, capacitance, continuity, diode
- configuration: function select, fixed range by index (`MIN`/`MAX`/`DEF`
  accepted), auto/manual ranging, rate F/M/S, DC input impedance 10 MΩ / 10 GΩ
  where the meter accepts it
- instrument identity, error-queue drain, `*RST`, `*CLS`, transport recovery

It does not implement (v1):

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

The UT161E appears as a CH9329 bridge (`1a86:e429`). Find its node with
`lsusb | grep -i "1a86:e429"` or `find_hidraw(0x1A86, 0xE429)`; the node is
root-owned, so grant access with a udev rule or run the test suite with
`sudo -n`.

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

### UNI-T UT161E

```python
import asyncio

from scietex.hal.dmm.transport import find_ut161_transport
from scietex.hal.dmm.unit.ut161 import UT161E


async def main() -> None:
    dmm = UT161E(find_ut161_transport())
    if await dmm.connect() is not True:
        raise SystemExit("device did not identify as a UT161E")
    try:
        print(await dmm.identify())
        print(await dmm.read_data())
        reading = await dmm.measure()
        print(reading.value, reading.unit, reading.overload)
        await dmm.set_range(1)       # manual rung on the dialed function
        await dmm.set_auto_range(True)
    finally:
        await dmm.close()


asyncio.run(main())
```

- The rotary dial selects the function and software cannot move it;
  `measure(function=...)` only accepts the dialed function.
- Range and auto-range work on the dialed function.
- There is no SCPI, no error queue, no integration rate and no input-impedance
  switch.

### UNI-T UT8806E

```python
import asyncio

from scietex.hal.dmm.base import MeasurementFunction
from scietex.hal.dmm.transport import UsbtmcDevice
from scietex.hal.dmm.unit.ut8806 import UT8806E


async def main() -> None:
    dmm = UT8806E(UsbtmcDevice("/dev/usbtmc0"))
    if await dmm.connect() is not True:
        raise SystemExit("device did not identify as a UT8806E")
    try:
        print(await dmm.identify())
        await dmm.set_function(MeasurementFunction.DCV)
        await dmm.set_range(2)                 # 20 V
        reading = await dmm.measure()
        print(reading.value, reading.unit, reading.overload)
        print("errors:", await dmm.read_errors())
    finally:
        await dmm.close()


asyncio.run(main())
```

- The UT8806E speaks its own SCPI dialect, distinct from the RIGOL DM3000
  family. The error queue is queried with `SYST:ERR:NEXT?`; the bare
  `SYST:ERR?` form wedges the USBTMC endpoint.
- AC measurements take about 4.8 s on this device, above the transport's 4.5 s
  guard, so the driver defaults to a 10.0 s per-query timeout.
- The device reports ranges as full-scale values, not indices; the driver maps
  between the two.
- There is no integration-rate control (the device exposes NPLC, not F/M/S) and
  no SCPI command for the input impedance; both capabilities are advertised as
  unsupported.

The same driver works over the RS-232C port (or a USB-serial adapter) with
[`SerialDevice`](src/scietex/hal/dmm/transport/serial.py). The UT8806E's serial
port defaults to 9600 baud, 8 data bits, no parity, one stop bit:

```python
from scietex.hal.dmm.transport import SerialDevice
from scietex.hal.dmm.unit.ut8806 import UT8806E

dmm = UT8806E(SerialDevice("/dev/ttyUSB0", baud_rate=9600))
```

The serial transport configures the line raw on open and bounds every read
with `select()`, so a silent device costs one timeout instead of wedging the
port; stale input is flushed before the next query.

The same driver works over the LAN SCPI raw socket on port 5025 with
[`TcpDevice`](src/scietex/hal/dmm/transport/tcp.py):

```python
from scietex.hal.dmm.transport import TcpDevice
from scietex.hal.dmm.unit.ut8806 import UT8806E

dmm = UT8806E(TcpDevice("192.168.10.5", 5025))
```

The UT8806E's SCPI socket accepts one connection at a time, so the transport
holds one connection for the life of the session and never reconnects per
query; `reset()` recycles the existing connection. Firmware `V0.01.0085` was
also unreliable at accepting a new connection and wedged on `*RST`; firmware
`V1.01.0101` fixed both. The driver waits for `*OPC?` after `*RST` and does
not send `*CLS`, which is correct on both versions.

The same driver works over VXI-11 with
[`Vxi11Device`](src/scietex/hal/dmm/transport/vxi11.py), which wraps the
[`scietex.vxi11`](https://github.com/bond-anton/scietex.vxi11) client:

```python
from scietex.hal.dmm.transport import Vxi11Device
from scietex.hal.dmm.unit.ut8806 import UT8806E

dmm = UT8806E(Vxi11Device("192.168.10.5", "inst0"))
```

The transport resolves the core channel port through the portmapper, creates
one link for the life of the session and destroys it on close; `reset()`
destroys the link and creates a new one. The VXI-11 link is independent of the
SCPI raw socket, so the two can be used at the same time.

Drivers are also discoverable through the `scietex.hal.dmm.drivers` entry-point
group:

```python
from scietex.hal.dmm.registry import resolve_driver

driver = resolve_driver("rigol_dm3058e")
```

On the DM3058E, high-rate polling works by selecting the function once and
calling `measure()` with no argument: `measure(function)` sends the function
selection and an error-queue drain before reading, which costs roughly four
times a bare measurement query.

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

The UT161E advertises no measurement functions because the rotary dial selects
them:

```python
from scietex.hal.dmm.unit.ut161 import UT161E

UT161E.capabilities.measurement.functions   # () — the dial picks the function
UT161E.capabilities.measurement.ranges       # ranges for the dialed function
```

The UT8806E advertises all eleven functions, the manual range tables, a
readable and settable auto-range switch, and the error queue; rate and input
impedance are unsupported:

```python
from scietex.hal.dmm.unit.ut8806 import UT8806E

UT8806E.capabilities.measurement.functions   # all 11 functions
UT8806E.capabilities.measurement.rate.read   # False — NPLC, not F/M/S
UT8806E.capabilities.input_impedance.options # () — no SCPI command
```

Check `caps` before calling an optional accessor instead of catching
`NotImplementedError`.

## Documentation

- [docs/rigol-dm3058e-scpi.md](docs/rigol-dm3058e-scpi.md) — SCPI reference
  extracted from the vendor manuals and verified against the instrument: range
  tables, rates, accuracy, error model, gotchas for driver authors
- [docs/usbtmc-device.md](docs/usbtmc-device.md) — device node, permissions,
  timeout behaviour, recovery procedure
- [docs/unit-ut161-protocol.md](docs/unit-ut161-protocol.md) — UT161 frame
  format, CH9329 report framing, commands, mode and range tables
- [docs/unit-ut8806e-scpi.md](docs/unit-ut8806e-scpi.md) — UT8806E SCPI
  reference: function spellings, device-observed range tables, overload
  sentinel, timing and manual discrepancies

## Testing

```sh
pytest                      # offline: fakes and pty-backed transport tests
RUN_HARDWARE_TESTS=1 pytest -m hardware   # against a connected instrument
```

`RUN_HARDWARE_TESTS=1 pytest -m hardware` covers both instruments. Set
`DMM_USBTMC_DEVICE` to point at a node other than `/dev/usbtmc0`,
`DMM_SERIAL_DEVICE` to point at a serial node other than `/dev/ttyUSB0`,
`DMM_TCP_HOST` / `DMM_TCP_PORT` to point at a TCP endpoint other than
`192.168.10.5:5025`, `DMM_VXI11_HOST` / `DMM_VXI11_DEVICE` to point at a
VXI-11 endpoint other than `192.168.10.5` / `inst0`, and `DMM_HIDRAW_DEVICE` to
override the hidraw node (default `/dev/hidraw7` via `find_hidraw`). The
UT8806E hardware suite selects its transport with `DMM_TRANSPORT=usbtmc`
(default), `DMM_TRANSPORT=serial`, `DMM_TRANSPORT=tcp` or
`DMM_TRANSPORT=vxi11`.

## License

MIT.
