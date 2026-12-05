> Extracted from UNI-T's protocol deck, the MIT reference implementation
> `antoinecellerier/dmm-tools`, and probe captures on the bench unit (UT161E over
> a CH9329 cable). Probe-verified facts override the documents.
>
> This file carries every framing rule, command, mode byte and range the driver
> depends on. Keep it in sync with `unit/ut161/frames.py` and `unit/ut161/codes.py`.

# UNI-T UT161 series USB HID protocol (driver-author extract)

## 1 Overview

- UNI-T UT161 series (bench unit: UT161E, 22,000-count handheld) with a USB
  module. Two bridge chips are possible: CH9329 (`1a86:e429`) and CP2110
  (`10c4:ea80`). The bench unit uses CH9329; v0.3.0 implements only CH9329 and
  detects a CP2110 to report it as unsupported.
- The bridge presents a UART at 9600 baud, 8 data bits, no parity, 1 stop bit, no
  flow control. The line settings are irrelevant for CH9329 (pre-configured) and
  mandatory for CP2110 init.
- USB is **request/response telemetry**, not a streaming port: one host report
  carries one command frame, one device report carries one reply. Nothing
  arrives unsolicited; a non-blocking read after a completed transaction finds
  nothing.
- The function is a physical rotary dial on the meter. The protocol can cycle
  sub-modes within the current position and control range/auto-range, but it
  cannot select a measurement function.

## 2 Transport

### CH9329 (implemented, `transport/ch9329.py`)

- Host→meter HID report: `00 <len> <frame bytes>` — report ID `0`, then the UART
  payload length, then the frame. A 6-byte frame is written as
  `00 06 ab cd 03 5e 01 d9`. No init sequence: open `O_RDWR`, write a report,
  read a report.
- Meter→host: the read returns a **64-byte** HID report. `report[0]` is the
  **total UART byte count** that follows it, not a single frame length.
- **Report framing.** The byte count may span several complete frames: unread
  replies accumulate in the bridge and are prepended to the next report, so the
  fresh reply is the *last* complete frame. Split the stream `report[1 : 1+report[0]]`
  into frames by each frame's own `LEN` byte (`total = LEN + 3`) and take the
  last; bytes past `1 + report[0]` are stale padding from the previous transfer,
  not zero padding. Parse length-driven, never "read to 64". Observed:
  `1E AB CD 08 "UT161E" 03 06 AB CD 10 02 ...` — a name frame followed by a
  measurement frame in one report (`report[0] = 0x1E = 30`), the measurement
  frame being the fresh reply. Also observed: `0x5F` (GetName) answered
  `07 ab cd 04 ff 00 02 7b` followed by `.0003\x00\x07001\x03\x93`, the tail of
  the preceding 19-byte measurement frame.
- A reply may be split across reports; `report[0]` bounds the complete stream
  and each frame's own `LEN` decides where that frame ends. A reply that lacks
  `AB CD` or declares an oversized frame is a `FramingError`.

### CP2110 (detected, not implemented)

- `10c4:ea80`. HID report ID = byte count (1..63) followed by that many UART
  bytes, so a 19-byte frame arrives as ~19 one-byte reports and must be
  reassembled. Needs feature-report init: `41 01` (UART enable),
  `50 00 00 25 80 00 00 03 00` (9600/8N1), `43 02` (purge RX).
- Not implemented. The bridge layer is kept separable so a CP2110 transport can
  be added later; until then, autodetection raises a named error instead of
  timing out on a CH9329 report layout.

### Bridge autodetection

`transport.bridges.find_ut161_transport()` resolves the cable before a driver is
built; the UT161E driver stays transport-agnostic.

- `transport.hidraw.list_bridges()` lists every USB node in
  `/sys/class/hidraw`, parsed from `HID_ID` as `HidrawBridge(path, vendor_id,
  product_id)`; malformed or torn-down entries are skipped per entry.
- The first CH9329 (`1a86:e429`) wins and yields a **closed** `Ch9329Device`;
  the caller writes `UT161E(find_ut161_transport())`.
- A CP2110 (`10c4:ea80`) raises `transport.bridges.UnsupportedBridge`, a
  `TransportError` subclass naming the cable:
  `found CP2110 (10c4:ea80) at /dev/hidraw7; this bridge is not supported by the UT161 transport - use the CH9329 cable`.
- Any other HID node is ignored; nothing found raises `TransportError` naming
  `1a86:e429`. A machine with both cables resolves to the CH9329.
- Detection matches USB IDs only. A CP2110's IDs live in one-time-programmable
  memory, so a cable programmed with a vendor-specific pair instead of
  `10c4:ea80` is not recognised. Probing the CP2110 feature report `0x46`
  (Get Part Number) would identify the chip independently of its IDs but needs
  verified semantics and hardware; it is future work.

The raw-HID layer (`transport/hidraw.py`) owns one blocking descriptor, moves
one report per call, runs it on a single worker thread, and bounds each read with
`select()`. `drain()` discards queued input before every write; because the
meter never streams, a flush can only drop stale replies and late acks, never a
wanted one.

## 3 Frame format and checksum

```
AB CD <LEN> <payload...> <CHK_HI> <CHK_LO>

LEN = len(payload) + 2
CHK = (sum of AB, CD, LEN and every payload byte) & 0xFFFF, big-endian
```

Command frames carry a one-byte command payload: `AB CD 03 <cmd> <chk>`. A
measurement reply carries fourteen payload bytes (`LEN` = `0x10`).

Worked example — command `0x5E` (GetMeasurement):

```
AB + CD + 03 + 5E = 0xAB + 0xCD + 0x03 + 0x5E = 0x1D9  ->  CHK_HI CHK_LO = 01 D9
frame: AB CD 03 5E 01 D9
```

Worked example — the ack frame `AB CD 04 FF 00 02 7B`:
`0xAB + 0xCD + 0x04 + 0xFF + 0x00 = 0x27B` → `02 7B`.

`parse_frame` checks the length byte against the actual size and recomputes the
checksum. A mismatch means the bytes are not the reply that was asked for and
raises `UnexpectedResponse`.

## 4 Commands

| Byte | Name | Effect |
|---|---|---|
| `0x41` | MinMax | toggle MIN/MAX (MAX→MIN, 2-state) |
| `0x42` | ExitMinMax | leave MIN/MAX |
| `0x43` | INRUSH | enter inrush (clamp only) |
| `0x44` | Exit INRUSH | clamp only |
| `0x45` | ZERO | DC current zero (clamp only) |
| `0x46` | Range | first press locks the current rung, then +1 rung/press, wraps |
| `0x47` | Auto | back to auto-range |
| `0x48` | Rel | toggle REL |
| `0x49` | Select2 | Hz↔Duty% ring |
| `0x4A` | Hold | toggle HOLD |
| `0x4B` | Light | backlight toggle |
| `0x4C` | Select | cycle sub-modes within the dial position |
| `0x4D` | PeakMinMax | P-MAX→P-MIN (AC current) |
| `0x4E` | ExitPeak | leave peak |
| `0x4F` | Flight | flashlight (clamp only) |
| `0x5E` | GetMeasurement | one reading |
| `0x5F` | GetName | model name (ASCII, e.g. `UT161E`) |

The only reply to a control command is the ack `AB CD 04 FF 00 02 7B`
(payload `FF 00`), arriving 39–415 ms after the command. Ack caveats:

- Unsupported or invalid command bytes (`0x00`, `0x01`, `0x99`, `0xFF`) also
  ack, so **an ack is not proof a command took effect**. Verify state by polling
  `0x5E` and reading the next measurement frame.
- `0x5F` sometimes returns the ack first and the name second, sometimes the name
  alone. `0x5E` never acked in 20+ consecutive polls. A reader must tolerate a
  leading or leftover ack; the transport flushes pending input before every
  write and treats the ack as optional. When `0x5F` answers the ack `FF 00`
  first, the name frame follows about 110 ms later, so the driver reads twice to
  skip the ack.
- Because control commands are fire-and-forget, the driver sends them with
  `write()` and observes with `query(0x5E)`. A reply that is a stale ack is
  skipped by polling again (bounded).
- A `0x46` range press shows on the display ~120–260 ms later, while one query
  takes ~95 ms, so a single poll can still read the old rung; the driver settles
  after each press instead of counting presses.

## 5 Measurement frame

```
AB CD 10 <mode> <range> <display:7 ASCII> <bar:2> <flags:3> <CHK_HI> <CHK_LO>
```

`LEN` = `0x10` = 14 payload bytes + 2 checksum. Payload offsets:

| Offset | Field | Notes |
|---|---|---|
| 0 | mode | raw byte, no prefix; see §6 |
| 1 | range | low nibble is the index (`& 0x0F`); wire byte has a `0x30` high nibble |
| 2..8 | display | seven ASCII chars, right-aligned, space padded |
| 9..10 | bar | `byte9 * 10 + byte10`; segment count (46 max on the 22,000-count E+) |
| 11..13 | flags | three bytes, each `& 0x0F` after masking |

### Display decoding

1. `"  ---- "` (all dashes) or empty → no reading (`value=None`).
2. Strip spaces.
3. NCV (`0x14`): `"EF"` → level 0; all dashes → level = dash count.
4. Overload: strip a leading `+`/`-`, remove `.`; if the rest is `"OL"` →
   overload, sign preserved. Handles `" .OL   "`, `"  O.L  "`, `"  OL.  "`,
   `"    OL "`.
5. Else: optional sign, digits and `.` only → float. `-0` is valid. Anything else
   (nan/inf/exp) is unrecognised.
6. The unit comes from the mode+range table, never from the display text.

An unrecognised display yields `value=None, overload=None` rather than a
fabricated number. `Reading.overload` is `True` for every `OL` display and
`False` for a number; it is never `None` when the frame states it.

### Flag bitfields (mask `& 0x0F`)

- flags1: bit0 REL, bit1 HOLD, bit2 MIN, bit3 MAX.
- flags2: bit0 HV warning, bit1 low battery, bit2 **!AUTO** (set = manual),
  bit3 APO.
- flags3: bit0 bar polarity, bit1 P-MIN, bit2 P-MAX, bit3 AC/DC (set = AC; on
  AC+DC V it distinguishes the AC sub-frame).

`!AUTO` semantics: **set means manual range** — `auto_range = not (flags2 & 0x04)`.

## 6 Mode bytes (UT161E column)

| Byte | Function | | Byte | Function |
|---|---|---|---|---|
| `0x00` | ACV | | `0x0E` | DC mA |
| `0x01` | ACmV | | `0x0F` | AC mA |
| `0x02` | DCV | | `0x10` | DC A |
| `0x03` | DCmV | | `0x11` | AC A |
| `0x04` | Hz | | `0x12` | hFE |
| `0x05` | Duty % | | `0x14` | NCV |
| `0x06` | OHM | | `0x18` | LPF V |
| `0x07` | Continuity | | `0x19` | AC+DC V |
| `0x08` | Diode | | | |
| `0x09` | Capacitance | | | |
| `0x0C` | DC µA | | | |
| `0x0D` | AC µA | | | |

Not on the E: `0x0A`/`0x0B` (°C/°F, D only), `0x15` (LoZ V, D only), `0x13`
(Live), `0x16`/`0x17` (clamp). Bit 7 of the mode byte flags a secondary-display
frame (clamp meters only), not expected on this model. Observed on the bench:
dial at DC V reported `mode=0x02`, `range=0x30`.

## 7 Range tables, UT161E / UT61E+ (22,000 count)

Range byte low nibble → full scale:

| Mode | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|---|
| DCV | 2.2 V | 22 V | 220 V | 1000 V | | | | |
| ACV | 2.2 V | 22 V | 220 V | 1000 V | | | | |
| DCmV | 220 mV | | | | | | | |
| ACmV | 220 mV | | | | | | | |
| OHM | 220 Ω | 2.2 kΩ | 22 kΩ | 220 kΩ | 2.2 MΩ | 22 MΩ | 220 MΩ | |
| CAP | 22 nF | 220 nF | 2.2 µF | 22 µF | 220 µF | 2.2 mF | 22 mF | 220 mF |
| DCµA | 220 µA | 2200 µA | | | | | | |
| ACµA | 220 µA | 2200 µA | | | | | | |
| DCmA | 22 mA | 220 mA | | | | | | |
| ACmA | 22 mA | 220 mA | | | | | | |
| DCA | **unknown** | 20 A | | | | | | |
| ACA | **unknown** | 20 A | | | | | | |
| FREQ | 22 Hz | 220 Hz | 2.2 kHz | 22 kHz | 220 kHz | 2.2 MHz | 22 MHz | 220 MHz |
| AC+DC V | 2.2 V | 22 V | 220 V | 1000 V | | | | |
| LPF V | shares DCV | | | | | | | |
| hFE | 1000 β | | | | | | | |
| Duty | 100 % | | | | | | | |
| Diode | 2.2 V | | | | | | | |
| Continuity | 220 Ω | | | | | | | |

**DCA/ACA index 0 is undocumented.** The deck gives only `0x31` = 20 A for
current; the reference implementation has an unbacked placeholder for index 0.
Do not invent a full scale: `RANGES_BY_MODE` omits index 0 for `0x10`/`0x11`, so
a reading there resolves to no range. Verify on hardware if the dial is ever set
to A.

## 8 Timing

- ~95 ms per request/response in steady state (min 53 ms with a queued frame,
  mean 93.3 ms over 20 polls) ≈ 10.5 readings/s through the bridge.
- The meter itself updates its display ~3×/s: the value changes only every third
  poll. Polling faster repeats the same value; that is not an error.
- Request/response only. After 20 transactions a non-blocking read finds nothing.
  The meter does not stream unless `0x5D` (StartStream) is sent, and on this
  cable that command is documented to ack without streaming.

## 9 Capabilities

- Read: `read_data` (mode, range, auto-range, function) and `measure` (value,
  unit, function, overload) via one `0x5E` frame.
- Identify: `identify` reports `vendor="UNI-T"`, `model` from `0x5F` (GetName),
  empty serial and firmware. The device reports only the model; the CH9329 cable
  serial is not the meter's.
- Range control: `get_range` / `set_range` (the `0x46` cycle) and
  `set_auto_range` (`0x47`, and `0x46` to lock manual), validated against the
  current dialed mode's range table. `set_range` cycles by *observing* the frame,
  not counting presses, because the first press only locks the current rung.
  Disabling auto-range on an already-manual meter is a no-op: `set_auto_range`
  does not press `0x46`, so it cannot step the rung. Modes with no range table
  (NCV) report `range_index=None` from `read_data` and raise
  `NotImplementedError` from `get_range`. Whether a function can auto-range is a
  property of the mode byte, not the range-table length: single-range modes (mV,
  duty, continuity, diode, hFE, NCV) cannot auto-range, so `set_auto_range(True)`
  and `set_range(RangeSelector.DEF)` raise `NotImplementedError`, and `reset()`
  skips the auto-range step there. The A position (`0x10`/`0x11`) is manual-only:
  one 20 A range, no auto-range (`0x47`/`0x46` are ignored), so
  `set_auto_range(True)` and `set_range(RangeSelector.DEF)` raise there too.
  The frequency function (`0x04`) is the mirror case: auto-range only. The meter
  ignores `0x46` and the physical RANGE key only beeps, so `set_range` raises
  `NotImplementedError` for every manual selector; `RangeSelector.DEF` stays a
  no-op because auto-range is already on.
- Not supported: measurement-function selection (physical dial; `0x4C` only
  cycles sub-modes), SCPI (`command_set` empty), error queue, integration rate,
  input-impedance switch. `measurement.functions` is empty; `get_function` /
  `set_function` raise `NotImplementedError`. There is no power-on-reset command;
  `reset()` is best-effort, not a factory reset. MIN/MAX and peak hold the range
  manual and ignore `0x47`; `0x42`/`0x4E` restore auto-range, so `reset()` exits
  tracking first, then restores auto-range. Unsupported steps are skipped.

## 10 References

- UNI-T UT161 series protocol deck (mode bytes, range tables, command set).
- `antoinecellerier/dmm-tools` — Rust reference implementation, MIT licence
  (golden frame fixtures, CP2110 capture).
