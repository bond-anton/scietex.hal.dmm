# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.3.0] - 2026-12-05

### Added

- UT161 bridge autodetection. `transport.hidraw.list_bridges()` lists every USB
  hidraw node with its vendor and product IDs.
  `transport.bridges.find_ut161_transport()` returns a closed `Ch9329Device` for
  a `1a86:e429` cable and raises the new `UnsupportedBridge` for a `10c4:ea80`
  CP2110 cable, naming the bridge it found instead of letting the CH9329 report
  layout time out. `Ch9329Device.path` exposes the node.

## [0.2.1] - 2026-12-05

### Added

- `AUTO_RANGE_MODES` and `AUTO_ONLY_MODES` in `unit.ut161.codes`, describing
  which dial functions can auto-range and which are auto-range only.
- A hardware test covering `reset()` while MIN/MAX tracking is active.

### Fixed

- `UT161E.reset()` now exits HOLD, peak and MIN/MAX tracking before restoring
  auto-range. Tracking modes hold the range manual and ignore `0x47`, so the
  previous order raised `UnexpectedResponse` and left the meter in tracking.
- `set_auto_range(True)` and `set_range(RangeSelector.DEF)` raise
  `NotImplementedError` on functions without auto-range (mV, duty, continuity,
  diode, hFE, NCV and the 20 A position) instead of timing out; `reset()`
  skips the auto-range step there.
- `set_range()` raises `NotImplementedError` on the frequency function (`0x04`),
  which is auto-range only: the meter ignores `0x46` and the physical RANGE key
  only beeps.

## [0.2.0] - 2026-12-05

### Added

- UNI-T UT161E driver over USB HID (CH9329 bridge, `/dev/hidrawN`), registered
  as the `unit_ut161e` entry point.
- Binary UT161 frame codec: `AB CD <LEN> <payload> <CHK>`, mode/unit/range
  tables and display decoding for the 22,000-count UT161E.
- Zero-dependency hidraw transport (`HidrawHandle`) and CH9329 report bridge
  (`Ch9329Device`) with split-report reassembly and multi-frame reports.
- UT161E capability profile: read-only identity, range and auto-range control
  on the dialed function. Function selection is not advertised because the
  rotary dial cannot be moved from software.
- Hardware acceptance suite for the UT161E and a `hidraw_path` fixture with the
  `DMM_HIDRAW_DEVICE` override.
- Protocol reference `docs/unit-ut161-protocol.md`.

### Fixed

- CH9329 reports that carry several concatenated frames are split by each
  frame's own length byte; the newest frame is returned as the reply.
- A stale name frame left by the ack-then-name sequence of `0x5F` no longer
  poisons the next measurement query; the driver validates the payload shape
  and retries within a bounded budget.
- Range selection settles after each `0x46` press instead of counting presses,
  so a lagging display cannot over-step or wrap past the target.
- `set_auto_range` is idempotent and no longer steps the rung when disabling an
  already-manual meter.

## [0.1.0] - 2026-12-05

### Added

- Packaging for `scietex.hal.dmm` with implicit namespace parents under `src/`.
- Capability model: measurement functions, integration rates, range tables,
  input impedance, command-set dialects and static model specifications.
- Frozen `msgspec` snapshots (`Identity`, `DmmState`, `Reading`) whose `None`
  fields mean "the driver cannot report this", never zero or `False`.
- Error hierarchy rooted at `DmmError`, including a SCPI error that keeps the
  numeric code, the device message and the offending command.
- Transport contract (`TransportProtocol`) for atomic write-then-read queries,
  plus the message-size and error-drain limits.
- `DigitalMultimeterProtocol`: the transport-agnostic driver contract, with
  capability-derived `supports_*` and `can_*` properties.
- Pure SCPI framing helpers: command encoding and response splitting that
  discards the padding the kernel `usbtmc` driver leaves past the terminator.
- Driver registry over the `scietex.hal.dmm.drivers` entry point group; one
  broken entry point does not abort discovery of the rest.
- `UsbtmcDevice`: a stdlib-only USBTMC transport over `/dev/usbtmcN` with a
  single worker thread, one in-flight read, a 4.5 s guard below the kernel's
  5 s timeout, padding-tolerant framing and a dead state that only `reset()`
  clears.
- Sysfs re-enumeration helpers that cycle the USB `authorized` flag and wait
  for the node to reappear.
- RIGOL DM3000 SCPI dialect: explicit setter, query and reply token tables,
  because `:FUNCtion?` answers with short tokens while the setter takes long
  ones, and `:RATE:<fn>?` answers with full words.
- `DM3058E` driver: 11 measurement functions, verified range tables, F/M/S
  rate, manual/auto ranging, DC input impedance, identity, error-queue drain
  and transport recovery.
- Vendor reference in `docs/rigol-dm3058e-scpi.md` extracted from the RIGOL
  programming guide and user's guide and corrected against the instrument.
- `docs/usbtmc-device.md` covering the device node, udev rule, timeout trap and
  recovery procedure.

### Fixed

- USBTMC: terminal failures now force a sysfs power-cycle on the next reset;
  a cancelled query and a blocked `close()` mark the transport dead, and
  `reset()` refuses a never-opened or cleanly closed transport.
