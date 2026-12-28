> Extracted from UNI-T's UT8806E programming manual and verified against the
> bench unit (firmware `V0.01.0085`, later `V1.01.0101`) over `/dev/usbtmc0`,
> `/dev/ttyUSB0` and the LAN SCPI socket. Probe-verified facts override the
> manual; where the two disagree, the device is authoritative and the
> discrepancy is recorded below.
>
> This file carries every command, range and timing fact the driver depends on.
> Keep it in sync with `unit/ut8806/dialect.py` and `unit/ut8806/ranges.py`.

# UNI-T UT8806E SCPI Reference (driver-author extract)

## 1 Device summary

- UNI-T UT8806E, 6½-digit desktop DMM, 1000 V DCV / 750 V ACV / 10 A / 100 MΩ.
- SCPI over USB-TMC or RS-232C, `\n` terminator. USB VID:PID `0483:5740`,
  product string `UT8806`. The RS-232C port defaults to 9600 baud, 8 data bits,
  no parity, one stop bit.
- The dialect is its own, distinct from the RIGOL DM3000 family: the function
  setter takes a quoted short spelling (`FUNC "VOLT:DC"`), the range commands
  are `<function>:RANG` rather than `:MEAS:<function>`, the integration time is
  NPLC rather than a F/M/S rate, and there is no `CMDSET` command.
- `*IDN?` returns four comma-separated fields: manufacturer, model, serial,
  firmware. The model field is `UT8806`, not `UT8806E`:

```
UNI-T,UT8806,AHM2624330009,SW V0.01.0085
```

## 2 Connection facts

- Transport: USB-TMC (`/dev/usbtmcN`), serial (`/dev/ttyUSB*`, 9600 8N1),
  TCP (SCPI raw socket, port 5025) or VXI-11 (core channel, port 49152),
  `\n` terminator. The same SCPI dialect works over all four links.
- `*IDN?` model field is `UT8806`; the driver's `MODEL` matches that field.
- The error queue is queried with `SYST:ERR:NEXT?`. The bare `SYST:ERR?` form
  **wedges the USBTMC endpoint** (errno 110) on this device; only the explicit
  `:NEXT` form replies.
- Set commands are written without a following read; the transport's
  `write()`/`query()` split handles this.
- `*RST` takes about 4 s to complete. A `*CLS` sent after `*RST` (or after any
  `*CLS` followed by a `FUNC` write) puts the device into a slow state where
  the next `FUNC` write stalls for over 10 s and the serial link stops
  answering. `*RST` already clears the error queue, so the driver waits for
  `*OPC?` after `*RST` and does **not** send `*CLS` in `reset()`. A `*CLS`
  followed by a query (as in `connect()`) is fine; the stall is specific to
  `*CLS` followed by a `FUNC` write.

### TCP/IP (LAN) facts

- The bench unit is at `192.168.10.5`, hostname `UNIT.local`, mDNS service
  `-UT8806#AHM2624330009`. Open ports: **5025** (SCPI raw socket), 111
  (portmapper), 80 (LXI web page `LXI-UNIT-UT8806`), 49152 (VXI-11). Ports
  5024 and 23 are closed.
- SCPI over TCP port 5025 works with the same dialect and `\n` terminator:
  `*IDN?` → `UNI-T,UT8806,AHM2624330009,SW V0.01.0085\n`, `FUNC?` →
  `"VOLT:DC"\n`, `MEAS:VOLT:DC?` → e.g. `-0.41559148E-03\n`.
- **The socket accepts one connection at a time.** A second connection opened
  while the first is still open wedges (no reply) and leaves the first
  connection working. The transport therefore holds one connection for the
  life of the session and never reconnects per query; `reset()` recycles the
  existing connection.
- **Firmware `V0.01.0085` was unreliable at accepting a new connection**: a
  reconnect after a close often timed out or was reset, with no clean cooldown
  pattern (gaps of 0.5 s and 2 s sometimes worked, 1 s and 3 s sometimes did
  not), and reconnect churn left `-101,"Invalid character"` or
  `-350,"Queue overflow"` on the error queue. **Firmware `V1.01.0101` fixed
  this**: five consecutive close/reconnect cycles at 0.3 s spacing all
  succeeded, and the error queue stayed clean. The single-connection limit
  itself is unchanged.
- **`*RST` wedges the socket on firmware `V0.01.0085`** the same way it wedges
  the serial link: `*RST` followed by a query timed out. **Firmware
  `V1.01.0101` fixed this too**: `*RST;*OPC?` returns `0` and the next query
  succeeds. The driver's `reset()` still waits for `*OPC?` after `*RST` and
  does not send `*CLS`, which is correct on both firmware versions.

### VXI-11 facts

- The device serves the VXI-11 core channel (RPC program `0x0607AF`, version 1)
  on port **49152**, resolved through the portmapper on port 111. The device
  name is `inst0`.
- `create_link` answers `max_recv_size = 1024`, so every `device_write` block
  and every `device_read` request is capped at 1024 bytes; the client chunks
  writes and loops reads until the device signals `RX_END`.
- The VXI-11 link is independent of the SCPI raw socket on port 5025: both can
  be open at the same time, and the single-connection limit of the raw socket
  does not apply to the VXI-11 link.
- The same SCPI dialect and `\n` terminator work over VXI-11: `*IDN?` →
  `UNI-T,UT8806,AHM2624330009,SW V1.01.0101\n`, `MEAS:VOLT:DC?` → a numeric
  reading. The full 9-test hardware sweep passes over VXI-11 on firmware
  `V1.01.0101`.

## 3 Timing

- The device defaults to 10 PLC, which is slow. A DC measurement takes about
  2.5 s; an AC measurement takes about 4.8 s.
- AC functions have no NPLC or speed control: the measurement time is fixed by
  the AC filter. `VOLT:AC:BAND` / `CURR:AC:BAND` select the filter bandwidth
  (`3|20|200` Hz) but do not change the measurement time.
- The USBTMC transport's default user-space guard is 4.5 s, strictly below the
  ~5 s kernel read timeout. An AC measurement at ~4.8 s exceeds that guard, and
  over a 9600-baud serial link an AC measurement can exceed 6 s, so the UT8806
  driver defaults to a **10.0 s** per-query timeout. A timed-out USBTMC query
  wedges the endpoint until the kernel timeout clears or the device is
  re-enumerated; a serial timeout is bounded by `select()` and does not wedge
  the port.

## 4 Function selection

`FUNC "<short>"` selects a function; `FUNC?` returns the quoted short spelling.
The device truncates the diode token to `"DIOD"`, so that spelling is mapped
explicitly alongside the full enum values.

| Function | Set spelling | `FUNC?` reply |
|---|---|---|
| DC voltage | `VOLT:DC` | `VOLT:DC` |
| AC voltage | `VOLT:AC` | `VOLT:AC` |
| DC current | `CURR:DC` | `CURR:DC` |
| AC current | `CURR:AC` | `CURR:AC` |
| 2-wire resistance | `RES` | `RES` |
| 4-wire resistance | `FRES` | `FRES` |
| Capacitance | `CAP` | `CAP` |
| Frequency | `FREQ:VOLT` | `FREQ:VOLT` |
| Period | `PER:VOLT` | `PER:VOLT` |
| Continuity | `CONT` | `CONT` |
| Diode | `DIOD` | `DIOD` |

`MEAS:<short>?` performs a one-shot measurement for the named function.

## 5 Range tables

The device reports the selected range as a **full-scale value**, not an index:
`<function>:RANG?` answers e.g. `+2.00000000E+01`. The driver maps index ↔
full scale through `range_for_full_scale` (`rel_tol=1e-6`).

`<function>:RANG <value>` sets the range; `<function>:RANG MIN|MAX|DEF` selects
the sentinel. `<function>:RANG:AUTO ON|OFF` and `<function>:RANG:AUTO?` read and
write the auto-range switch.

### Device-observed tables (authoritative)

The device's range tables disagree with its own programming manual. The tables
below were enumerated on the bench unit by stepping `<function>:RANG` through
every candidate and reading `<function>:RANG?` back with a clean
`SYST:ERR:NEXT?`.

| Function | Ranges (full scale) |
|---|---|
| DCV | 200 mV, 2 V, 20 V, 200 V, 1000 V (5) |
| ACV | 200 mV, 2 V, 20 V, 200 V, 750 V (5) |
| DCI | 200 µA, 2 mA, 20 mA, 200 mA, 2 A, 10 A (6) |
| ACI | 20 mA, 200 mA, 2 A, 10 A (4) |
| RES2W | 200 Ω, 2 kΩ, 20 kΩ, 200 kΩ, 2 MΩ, 10 MΩ, 100 MΩ, 1 GΩ (8) |
| RES4W | 200 Ω, 2 kΩ, 20 kΩ, 200 kΩ, 2 MΩ (5) |
| CAP | 2 nF, 20 nF, 200 nF, 2 µF, 20 µF, 200 µF, 2 mF, 100 mF (8) |
| FREQ | 200 mV, 2 V, 20 V, 200 V, 750 V (5) |
| PERIOD | 200 mV, 2 V, 20 V, 200 V, 750 V (5) |

Continuity and diode accept no range parameter and have no table.

### Manual discrepancies

The programming manual lists different tables for three functions:

| Function | Manual | Device |
|---|---|---|
| RES2W | 200 Ω … 1 MΩ, 10 MΩ, 100 MΩ (7) | 2 MΩ instead of 1 MΩ, plus 1 GΩ (8) |
| RES4W | same 7 as RES2W | 200 Ω … 2 MΩ (5) |
| CAP | 2 nF … 2 µF, 200 µF, 10 mF (6) | 2 nF … 2 µF, 20 µF, 200 µF, 2 mF, 100 mF (8) |

The device-observed tables are authoritative; the driver uses them.

Frequency and period have no front end of their own: the device couples their
range index to the ACV input range, so their five entries carry the ACV full
scale while the `Range.unit` names the measured quantity.

## 6 Readings and overload

- A normal reading is a signed decimal, e.g. `+0.30877730E-04`.
- An overload is reported as the magnitude `+9.90000000E+37`. The driver treats
  any magnitude at or above `9.9e37` as an overload and keeps the numeric value.
- The manual's invalid-data marker `*` yields `(None, True)`.
- `parse_reading` returns `(value, overload)`.

## 7 Capabilities

- Read: `read_data` (function, range, auto-range) and `measure` (value, unit,
  function, overload).
- Identify: `identify` reports vendor, model, serial and firmware from `*IDN?`.
- Range control: `get_range` / `set_range` (full-scale value or
  `MIN`/`MAX`/`DEF`), `set_auto_range` / `get_auto_range`.
- Error queue: `read_errors` drains `SYST:ERR:NEXT?`.
- Reset: `*RST`; clear: `*CLS`; recovery: `recover()` reopens the pipe, clears
  status and drains the error queue.
- Not supported: integration rate (the device exposes NPLC, not the protocol's
  F/M/S rate; `rate=Access(read=False, write=False)` and the accessors raise
  `NotImplementedError`), input impedance (no SCPI command;
  `input_impedance` unsupported), command set (no `CMDSET`).
- Temperature: the device has a temperature function, but the
  `MeasurementFunction` enum has no `TEMP` member, so it is skipped for v1.

## 8 References

- UNI-T UT8806E Programming Manual (`UT8806E_programming_manual.pdf`).
- UNI-T UT8806E User Manual (`UT8806E.pdf`).
