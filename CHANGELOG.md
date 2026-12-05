# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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
