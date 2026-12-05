> Extracted from the vendor PDFs and verified against the instrument.
>
> Sources: `DM3058_ProgrammingGuide_EN.pdf` (207 pp), `DOC018671035.pdf`
> (DM3058/DM3058E User's Guide, 138 pp), `DOC020530389.pdf` (Russian quick
> start). Values marked "observed" or "verified" were executed against a
> DM3058E at firmware `01.01.00.02.03.01` over `/dev/usbtmc0`.
>
> This file stands alone: it carries every command, range, rate and accuracy
> number the driver depends on. Keep it in sync with `rigol/dm3000/ranges.py`.

# RIGOL DM3058/DM3058E SCPI Reference (driver-author extract)

## 1 Device summary

- RIGOL DM3058 / DM3058E, 5½-digit dual-display bench DMM, 256x64 monochrome LCD.
- DM3058E has USB-TMC and RS-232 only. DM3058 adds GPIB and LAN.
- SCPI over USB-TMC, `\n` terminator. Command dialects switchable at run time: `CMDSET {RIGOL|AGILENT|FLUKE}` / `CMDSET?`. Power-on default is RIGOL.
- USB VID:PID `1ab1:09c4` (USBTMC), product string `DM3000 SERIES`.

`*IDN?` example:

```
Rigol Technologies,DM3058E,DM3R254503429,01.01.00.02.03.01
```

## 2 Connection facts

- Transport: USB-TMC (VID:PID `1ab1:09c4`, product string `DM3000 SERIES`) or RS-232 on the DM3058E; the DM3058 adds GPIB and LAN.
- Line terminator: `\n`.
- Command dialect at power-on: RIGOL. Switch with `CMDSET {RIGOL|AGILENT|FLUKE}`; query with `CMDSET?`.
- `*IDN?` returns four comma-separated fields: manufacturer, model, serial, firmware version.

## 3 Measurement rate

Table 3-10. Setting a range forces manual ranging; `:MEAS {AUTO|MANU}` selects auto/manual ranging. Diode and continuity rates are fixed. Capacitance is fixed at Slow / 3.5 digits. Frequency and period are fixed at Slow / 5.5 digits.

| Param | Meaning | Readings/s | Refresh |
|---|---|---|---|
| F | FAST | 123 | 50 Hz |
| M | MEDIUM | 20 | 20 Hz |
| S | SLOW | 2.5 | 2.5 Hz |

Rate determines resolution: FAST and MEDIUM give 4.5 digits, SLOW gives 5.5 digits.

After `*RST` the DC voltage rate is `S` (SLOW), verified on the instrument — not FAST. Select FAST explicitly when 4.5 digits are sufficient.

Cost per operation on this unit: a bare `:MEAS:<function>?` round trip is about 8 ms (≈123 rdg/s, the FAST rate); writing `:FUNC:<function>` is about 36 ms, because it is a configuration change followed by an error-queue drain. Poll with the function already selected and issue only measurement queries.

## 4 Range tables

Indices are what the driver encodes. Setting a range forces manual ranging (`:MEAS {AUTO|MANU}` selects auto/manual).

### Verified against the instrument (firmware 01.01.00.02.03.01)

`:FUNC?` replies with a short token, not the long `:FUNC` spelling, and the tokens differ from the manual's list. Range acceptance was probed by writing every index and reading `:MEAS:<function>:RANGe?` back with a clean `SYST:ERR?`.

| Function | Set spelling | `:FUNC?` reply | Accepted range indices |
|---|---|---|---|
| DC voltage | `:FUNC:VOLT:DC` | `DCV` | 0..4 |
| AC voltage | `:FUNC:VOLT:AC` | `ACV` | 0..4 |
| DC current | `:FUNC:CURR:DC` | `DCI` | 0..5 |
| AC current | `:FUNC:CURR:AC` | `ACI` | 0..3 (index 4 is clamped to 3, no error) |
| 2-wire resistance | `:FUNC:RES` | `2WR` | 0..6 |
| 4-wire resistance | `:FUNC:FRES` | `4WR` | 0..6 |
| Frequency | `:FUNC:FREQuency` | `FREQ` | 0..4 |
| Period | `:FUNC:PERiod` | `PERI` | 0..4 |
| Capacitance | `:FUNC:CAPacitance` | `CAP` | 0..5 |
| Continuity | `:FUNC:CONTinuity` | `CONT` | none |
| Diode | `:FUNC:DIODe` | `DIODE` | none |

Other verified replies: `:RATE:<function>?` returns the full word (`FAST`/`MEDIUM`/`SLOW`) although the setter takes `F`/`M`/`S`; `:MEAS:VOLT:DC:IMPedance?` returns `10M`; `:MEAS:VOLT:DC:FILTer?` returns `OFF` while `:MEAS:CURR:DC:FILTer?` returns lowercase `off`; `SYST:VERS?` returns `1999.0`; `:MEAS?` returns the `TRUE`/`FALSE` new-data flag, not a value; `TRIG:COUN?` and `SAMP:COUN?` return `1` after reset.

Open-input sentinel: an over-range reading (open leads on resistance, continuity, diode) is reported as `9.000000E+15`, not an IEEE infinity or `9.9E37`. Treat any magnitude at or above `9.0e15` as overload.

`:ROUTe:TERMinals?` and `:DISPlay:TEXT` did not answer within the 2 s guard on this unit; do not use them. A timed-out query wedges the endpoint until USB re-enumeration.

### DC voltage (Table 3-4)

| Index | Range | Resolution |
|---|---|---|
| 0 | 200 mV | 100 nV |
| 1 | 2 V | 1 µV |
| 2 | 20 V | 10 µV |
| 3 | 200 V | 100 µV |
| 4 | 1000 V | 1 mV |

MIN=200 mV, MAX=1000 V, DEF=20 V.

### AC voltage (Table 3-5)

| Index | Range |
|---|---|
| 0 | 200 mV |
| 1 | 2 V |
| 2 | 20 V |
| 3 | 200 V |
| 4 | 750 V |

MIN=200 mV, MAX=750 V, DEF=20 V.

### DC current (Table 3-6)

| Index | Range | Resolution |
|---|---|---|
| 0 | 200 µA | 1 nA |
| 1 | 2 mA | 10 nA |
| 2 | 20 mA | 100 nA |
| 3 | 200 mA | 1 µA |
| 4 | 2 A | 10 µA |
| 5 | 10 A | 100 µA |

MIN=200 µA, MAX=10 A, DEF=200 mA.

### AC current (Table 3-7)

| Index | Range |
|---|---|
| 0 | 20 mA |
| 1 | 200 mA |
| 2 | 2 A |
| 3 | 10 A |

MIN=20 mA, MAX=10 A, DEF=200 mA.

### 2-wire resistance (Table 3-8)

| Index | Range |
|---|---|
| 0 | 200 Ω |
| 1 | 2 kΩ |
| 2 | 20 kΩ |
| 3 | 200 kΩ |
| 4 | 1 MΩ |
| 5 | 10 MΩ |
| 6 | 100 MΩ |

MIN=200 Ω, MAX=100 MΩ, DEF=200 kΩ.

### 4-wire resistance

Same index table as Table 3-8 (indices 0..6), default 3 (200 kΩ).

### Capacitance (Table 3-9)

| Index | Range |
|---|---|
| 0 | 2 nF |
| 1 | 20 nF |
| 2 | 200 nF |
| 3 | 2 µF |
| 4 | 200 µF |
| 5 | 10000 µF |

MIN=2 nF, MAX=10000 µF, DEF=200 nF.

### Frequency and period

The range index selects the AC voltage range (Table 3-5), indices 0..4, default 2 (20 V). Measurable span 20 Hz - 1 MHz. Continuity and diode take no range parameter.

## 5 RIGOL command reference

<!-- command names from the programming guide; parameter values verified on the unit where section 4 or the row itself says "observed" or "verified" -->

### IEEE-488 core

| Command | Meaning |
|---|---|
| `*IDN?` | Identify; returns comma-separated fields |
| `*RST` | Reset to power-on defaults |
| `*CLS` | Clear status; clears error queue and event registers |
| `*ESR?` | Query event-status bitmask |
| `CMDSET {RIGOL\|AGILENT\|FLUKE}` | Select command dialect |
| `CMDSET?` | Query current dialect |

### System and status

| Command | Meaning |
|---|---|
| `SYSTem:ERRor?` | Read next error queue entry |
| `SYSTem:VERSion?` | Query SCPI version |
| `*ESR?` | Event-status register bitmask |

### Function select

| Command | Meaning |
|---|---|
| `:FUNCtion:<function>` | Select measurement function (11 spellings, see 4) |
| `:FUNCtion?` | Query selected function; returns a SHORT token (`DCV`, `2WR`, `DIODE`, …), not the setter spelling |

### Measure / configure

| Command | Meaning |
|---|---|
| `:MEASure:<fn> {<range>\|MIN\|MAX\|DEF}` | Set the measurement range for the named function (enumerated index). Function selection is `:FUNCtion:<fn>`, not this |
| `:MEASure:<fn>:RANGe?` | Query measurement range; returns the bare index digit |
| `:MEAS {AUTO\|MANU}` | Auto/manual ranging. No query exists → the active mode is unreportable |
| `:MEASure:VOLTage:DC:IMPEdance {10M\|10G}` | Set DC input impedance; `?` queries and returns `10M` or `10G`. The 10 G option applies only to the 200 mV and 2 V DC ranges (Prog. Guide 3-30). Observed: after writing `10G` on the 20 V range the query still returns `10M` with no error — treat the readback as unreliable |
| `:MEASure:VOLTage:DC:FILTer[:STATe] {ON\|OFF\|1\|0}` | Query/set the AC filter under DC voltage; `?` returns `ON` or `OFF` (Prog. Guide 3-31). Observed: `OFF` |
| `:MEASure:CURRent:DC:FILTer[:STATe] {ON\|OFF\|1\|0}` | Query/set the AC filter under DC current. Observed: returns lowercase `off` — compare case-insensitively |

### Rate

| Command | Meaning |
|---|---|
| `:RATE:<function> {F\|M\|S}` | Set measurement rate for the named function (see Table 3-10); valid only while that function is selected |
| `:RATE:<function>?` | Query measurement rate; returns the full word `FAST`, `MEDIUM` or `SLOW`, not the single letter (verified on the instrument) |

### Trigger / sample

| Command | Meaning |
|---|---|
| `:TRIGger:SOURce {AUTO\|SINGLE\|EXT}` | Set/query trigger source: AUTO = auto trigger, SINGLE = single trigger, EXT = external trigger. `?` returns `AUTO`, `SINGLE` or `EXT` (Prog. Guide 3-58) |
| `:TRIGger:AUTO:INTErval <ms>` | Auto-trigger interval; default 8 ms (Fast) / 50 ms (Medium) / 400 ms (Slow); range up to 2000 ms (Prog. Guide 3-58) |
| `:TRIGger:AUTO:HOLD {ON\|OFF}` | Hold function under auto trigger; returns `ON` (1) / `OFF` (0) |
| `:TRIGger:AUTO:HOLD:SENSitivity {0\|1\|2\|3}` | Auto-trigger delay sensitivity, 0.01% / 0.1% / 1% / 10% (Table 3-11) |
| `:TRIGger:COUNt <n>` | Set trigger count; range 1..2000 and `INF` <!-- unverified: exact range not directly read in this pass --> |
| `:SAMPle:COUNt <n>` | Set sample count; range 1..2000 and `INF` <!-- unverified: exact range not directly read in this pass --> |

### Data

| Command | Meaning |
|---|---|
| `:MEASure?` | Query whether a new reading has been acquired under the current trigger setting; returns `TRUE` or `FALSE` (Prog. Guide 3-27). In RIGOL dialect this is the new-data flag, not a measurement query |
| `:MEASure:<function>?` | Read the measured value of the named function; returns decimal ASCII in scientific notation, no unit |
| `:DATA:POINts?` | Query the number of readings held in internal memory |
| `:DATA:FEED RDG_STORE,{"CALCulate"\|""}` | Select whether `INITiate` readings are stored internally |

`READ?`, `FETCh?` and `INITiate` belong to the **AGILENT** dialect only. In RIGOL dialect they are rejected with `-113,"Undefined header"`. Observed on this firmware: `FETCh?` does not answer even after `CMDSET AGILENT`, while `READ?` does.

### Display

| Command | Meaning |
|---|---|
| `:FUNCtion2?` | Query the secondary (vice) display function; returns `DCV`, `ACV`, `DCI`, `ACI`, `2WR`, `CAP`, `4WR`, `FREQ` or `PERI`. Valid only when the secondary display is enabled (Prog. Guide 3-20) |
| `:FUNCtion2:VALUe1?` | Query the main-display measured value (secondary display enabled only) |
| `:FUNCtion2:VALUe2?` | Query the vice-display measured value (secondary display enabled only) |

The `:FUNCtion2:*` set (`:VOLTage:DC`, `:VOLTage:AC`, `:CURRent:DC`, `:CURRent:AC`, `:FREQuency`, `:PERiod`, `:RESistance`, `:FRESistance`, `:CAPacitance`) configures the secondary measurement, plus `:FUNCtion2:ON?` and `:FUNCtion2:CLEar`.

### Input / route

<!-- unverified: no RIGOL input/route command names (e.g. input terminal routing) were directly confirmed within the read budget; do not assume — check the manual's :INPut or :ROUTe subsystem before use -->

## 6 Error and status model

`SYST:ERR?` returns `0,"No error"` when clean, else `<code>,"<message>"`. `SYST:VERSion?` returns the instrument's SCPI version, e.g. `1999.0` (Prog. Guide 2-14/2-15). `*ESR?` returns the event-status bitmask: 4 = query error, 8 = device error, 16 = execution error, 32 = command error. Error queue and event registers are cleared by `*CLS`. Callers reading a query they did not await get `-410,"Query INTERRUPTED"`.

Errors observed in the manual's Example 8 (page 6-17):

| Message | Error type |
|---|---|
| `query interrupted` | query error (-410 type) |
| `syntax error` | command error |
| `Parameter error` | execution error |
| `Query Unterminated` | query error |
| `setting unacceptable` | device error |

## 7 Accuracy specifications

Accuracy is `% of reading + % of range`. Conditions: 30 min warm-up, Slow rate, 18-28 °C (Doc. 6-2, 6-4). 20% over-range applies except DCV 1000 V, ACV 750 V, DCI and ACI 10 A.

### DC characteristics (Doc. Chapter 6, 6-2)

| Function | Range | 1 Year (23±5 °C) | Temp coeff. (0-18 / 28-55 °C) |
|---|---|---|---|
| DC Voltage | 200 mV | 0.015 + 0.004 | 0.0015 + 0.0005 |
| DC Voltage | 2 V | 0.015 + 0.003 | 0.0010 + 0.0005 |
| DC Voltage | 20 V | 0.015 + 0.004 | 0.0020 + 0.0005 |
| DC Voltage | 200 V | 0.015 + 0.003 | 0.0015 + 0.0005 |
| DC Voltage | 1000 V | 0.015 + 0.003 | 0.0015 + 0.0005 |
| DC Current | 200 µA | 0.055 + 0.005 | 0.003 + 0.001 |
| DC Current | 2 mA | 0.055 + 0.005 | 0.002 + 0.001 |
| DC Current | 20 mA | 0.095 + 0.020 | 0.008 + 0.001 |
| DC Current | 200 mA | 0.070 + 0.008 | 0.005 + 0.001 |
| DC Current | 2 A | 0.170 + 0.020 | 0.013 + 0.001 |
| DC Current | 10 A | 0.250 + 0.010 | 0.008 + 0.001 |
| Resistance (4-wire) | 200 Ω | 0.030 + 0.005 | 0.0030 + 0.0006 |
| Resistance (4-wire) | 2 kΩ | 0.020 + 0.003 | 0.0030 + 0.0005 |
| Resistance (4-wire) | 20 kΩ | 0.020 + 0.003 | 0.0030 + 0.0005 |
| Resistance (4-wire) | 200 kΩ | 0.020 + 0.003 | 0.0030 + 0.0005 |
| Resistance (4-wire) | 2 MΩ | 0.040 + 0.004 | 0.0040 + 0.0005 |
| Resistance (4-wire) | 10 MΩ | 0.250 + 0.003 | 0.0100 + 0.0005 |
| Resistance (4-wire) | 100 MΩ | 1.75 + 0.004 | 0.2000 + 0.0005 |
| Diode Test | 2 V | 0.05 + 0.01 | 0.0050 + 0.0005 |
| Continuity | 2000 Ω | 0.05 + 0.01 | 0.0050 + 0.0005 |

Notes: DCV ranges add 0.02 mV per volt over ±500 VDC on the 1000 V range. 2-wire resistance adds 0.2 Ω without REL. Current >7 A DC/AC RMS: 30 s on / 30 s off.

### AC characteristics (Doc. Chapter 6, 6-4)

True RMS AC Voltage (sine input >5% of range):

| Range | Frequency | 1 Year (23±5 °C) | Temp coeff. |
|---|---|---|---|
| 200 mV / 2 V / 20 V / 200 V / 750 V | 20 Hz - 45 Hz | 1.5 + 0.10 | 0.01 + 0.005 |
| 200 mV / 2 V / 20 V / 200 V / 750 V | 45 Hz - 20 kHz | 0.2 + 0.05 | 0.01 + 0.005 |
| 200 mV / 2 V / 20 V / 200 V / 750 V | 20 kHz - 50 kHz | 1.0 + 0.05 | 0.01 + 0.005 |
| 200 mV / 2 V / 20 V / 200 V / 750 V | 50 kHz - 100 kHz | 3.0 + 0.05 | 0.05 + 0.010 |

True RMS AC Current (sine input >5% of range):

| Range | Frequency | 1 Year (23±5 °C) | Temp coeff. |
|---|---|---|---|
| 20 mA | 20 Hz - 45 Hz | 1.5 + 0.10 | 0.015 + 0.015 |
| 20 mA | 45 Hz - 2 kHz | 0.50 + 0.10 | 0.015 + 0.006 |
| 20 mA | 2 kHz - 10 kHz | 2.50 + 0.20 | 0.015 + 0.006 |
| 200 mA | 20 Hz - 45 Hz | 1.50 + 0.10 | 0.015 + 0.005 |
| 200 mA | 45 Hz - 2 kHz | 0.30 + 0.10 | 0.015 + 0.005 |
| 200 mA | 2 kHz - 10 kHz | 2.50 + 0.20 | 0.015 + 0.005 |
| 2 A | 20 Hz - 45 Hz | 1.50 + 0.20 | 0.015 + 0.005 |
| 2 A | 45 Hz - 2 kHz | 0.50 + 0.20 | 0.015 + 0.005 |
| 2 A | 2 kHz - 10 kHz | 2.50 + 0.20 | 0.015 + 0.005 |
| 10 A | 20 Hz - 45 Hz | 1.50 + 0.15 | 0.015 + 0.005 |
| 10 A | 45 Hz - 2 kHz | 0.50 + 0.15 | 0.015 + 0.005 |
| 10 A | 2 kHz - 5 kHz | 2.50 + 0.20 | 0.015 + 0.005 |

Frequency/Period (Doc. 6-6, ranges 200 mV to 750 V): 20 Hz - 2 kHz, 2 - 20 kHz, 20 - 200 kHz: 0.01 + 0.003 (temp 0.002 + 0.001); 200 kHz - 1 MHz: 0.01 + 0.006 (temp 0.002 + 0.002).

## 8 Limits and safety ratings

- DC voltage input protection: 1000 V on all ranges (Doc. 6-3). AC voltage input protection: 750 Vrms on all ranges (Doc. 6-5).
- DC voltage input impedance: 10 MΩ or >10 GΩ selectable on the 200 mV and 2 V ranges; 10 MΩ ±2% on the 20 V, 200 V and 1000 V ranges (Doc. 6-3). Signals exceeding ±2.5 V on the 200 mV/2 V ranges pass through a 100 kΩ (typical) clamp.
- AC voltage input impedance: 1 MΩ ±2% in parallel with 100 pF on all ranges (Doc. 6-5).
- DC current: externally accessible 10 A / 250 V fast-blow fuse; internal 12 A / 250 V slow-blow fuse (Doc. 6-3). Continuous current above 7 A DC or 7 A AC RMS requires 30 s on / 30 s off (Doc. 6-2 note 5, 6-4 note 5).
- AC current max input: DC + AC peak < 300% of range; RMS current including DC < 10 A (Doc. 6-5).
- Continuity/diode: 1 mA ±5% source, <8 V open-circuit, 1000 V input protection (Doc. 6-3).

## 9 Gotchas for driver authors

- AC-current `:MEASure:CURRent:AC:RANGe?` is documented as returning "0, 1, 2, 3 or 4" while Table 3-7 defines only 0..3. Verified: writing index 4 is accepted with no error and `:RANGe?` still returns `3`, so the fourth write is silently clamped. Validate against 0..3 and raise rather than relying on the instrument.
- Capacitance index 3 = 2 µF and index 4 = 200 µF (the series jumps by 100x at that point); index 5 = 10000 µF. Do not interpolate a linear series.
- `:FUNCtion?` replies with short tokens, verified for all eleven functions: `DCV`, `ACV`, `DCI`, `ACI`, `2WR`, `4WR`, `FREQ`, `PERI`, `CAP`, `CONT`, `DIODE`. The `:FUNCtion:<x>` setter spellings are different (`:FUNC:VOLT:DC`, `:FUNC:CURR:AC`, `:FUNC:RES`, `:FUNC:FRES`, `:FUNC:FREQuency`, `:FUNC:PERiod`, `:FUNC:CAPacitance`, `:FUNC:CONTinuity`, `:FUNC:DIODe`). Keep two mappings.
- The selected command dialect **persists across sessions**. A unit left in `CMDSET AGILENT` rejects every RIGOL command with `-110`/`-113`, and measurement queries then return IEEE 488.2 blocks. Send `CMDSET RIGOL` unconditionally on connect.
- `:RATE:<fn>?` returns `FAST`/`MEDIUM`/`SLOW` although the setter takes `F`/`M`/`S`.
- `:MEAS?` is the new-data flag (`TRUE`/`FALSE`), not a measurement query. Using it as a value query yields garbage.
- Overload is reported as exactly `9.000000E+15` on open input; test `abs(value) >= 9.0e15` rather than looking for `inf` or `9.9E37`.
- `:ROUTe:TERMinals?` and `:DISPlay:TEXT` did not answer within a 2 s guard on this unit and left the endpoint needing recovery. Do not send them.
- Setting a range forces manual ranging. There is no query for auto/manual state.
- Incompatible Agilent commands on this instrument: `MEASure:VOLTage:DC:RATio`, `CONFigure:VOLTage:DC:RATio`, `[SENSe:]FUNCtion "VOLTage:DC:RATio"`, `CALibration?`, `CALibration:COUNt?`, `CALibration:SECure:CODE`, `CALibration:SECure:STATe`, `CALibration:STRing`, `CALibration:VALue`.
- Incompatible Fluke commands: `AACDC*`, `VACDC*`, `DBPOWER`, `DIODE2`, `^C`, `LOCS`, `LWLS`, `REMS`, `RWLS`.
