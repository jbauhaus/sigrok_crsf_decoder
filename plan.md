# Plan: full CRSF frame support + a real test suite

Status: proposed. Scope covers everything from "the two frames that work today" to "every frame type in the
TBS CRSF specification", plus the automated tests, harness and CI needed to keep it working.

## 1. Goal

Turn this fork into a decoder that:

1. Parses CRSF framing correctly for **all** documented frame types — broadcast (short header) and extended
   header (device ping/info, parameter read/write, commands, passthrough envelopes).
2. Validates and reports the CRC instead of labelling it, and never desynchronises on an unhandled or
   corrupt frame.
3. Decodes the payload of each frame type into human-readable annotations with correct units and scaling.
4. Is covered by automated tests that run **without** libsigrokdecode, plus golden tests against the two
   committed `.sr` captures, plus an optional sigrok-cli integration job.

Non-goals: changing the decoder's identity (`id = 'crsf'`, `inputs = ['uart']`), replacing the `uart` layer,
supporting the BST/I2C transport, or decoding payloads of stacked protocols underneath MSP/MAVLink/ArduPilot
envelopes (we name the envelope and annotate its raw payload; we do not decode the inner protocol).

## 2. Verified current state

Checked against this checkout, the captures, and libsigrokdecode sources — not assumed.

**Working today** (`crsf/pd.py`, 181 lines):

- `0x16 CRSF_FRAMETYPE_RC_CHANNELS_PACKED`: 16 channels of 11 bits, little-endian.
- `0x14 LINK_STATISTICS`: ten documented fields.

**Verified facts about the two `.sr` captures** (they are the only real-world material in the repo):

| Capture | Samples | Probe with data | Unitsize | UART | Frames |
| --- | --- | --- | --- | --- | --- |
| `elrs_crsf_400Mhz_500M_single_packet_16_chan_mode_4.sr` | 1,068,239 | `D0` (probe 0) only | 2 | **115200** 8N1 | one `0x16` |
| `elrs_crsf_400Mhz_500M_single_packet_link_status.sr` | 786,980 | `D0` (probe 0) only | 2 | **115200** 8N1 | one `0x14` |

Both decode cleanly with a valid CRC8/DVB-S2, and their minimum run length (~3469 samples at 400 MHz) pins
the baud rate at 115200, **not** the 400000/420000 that the filenames and `AGENTS.md` suggest:

```
0x16: C8 18 16 | DE F3 1E 2C C0 F7 0B F0 81 0F 7C E0 03 00 00 00 00 00 00 4C 7C E2 | 93   crc ok
0x14: C8 0C 14 | 2E 00 64 0E 00 04 02 00 00 00                                     | 28   crc ok
```

Decoded `0x16` channel values (`ch -> raw`): `990, 990, 176, 992, 191, 992, 992, 992, 992, 0, 0, 0, 0, 0,
1811, 1811`. Decoded `0x14` fields: `uplink rssi1=46, rssi2=0, lq=100, snr=14, antenna=0, rf_mode=4,
tx_power=2, down rssi=0, down lq=0, down snr=0`.

**Defects to fix** (all confirmed by reading `crsf/pd.py`):

| # | Defect | Where |
| --- | --- | --- |
| D1 | Only four sync bytes accepted (`0xEE, 0xEA, 0xC8, 0xEC`); the full device address table is missing, including `0x00` broadcast and telemetry sensors (`0xC0`, `0xC2`, `0xCE`, `0x80`, `0xEC`, `0xED`, `0x90`–`0x97` ESCs, …). | `sync_bytes` map |
| D2 | No CRC8/DVB-S2 validation. The last byte is annotated `Checksum crc8 poly 0xD5.` unconditionally. | both payload branches |
| D3 | Extended header frames (`type >= 0x28`) are treated as having the same layout as broadcast ones, so destination/origin bytes would be read as payload. | `count == 2` onward, no ext-header handling |
| D4 | Unhandled known types fall through to `Unknown packet type` and reset on the *current* byte, so the rest of the frame is re-parsed as new frames (desync). This is what corrupts captures containing `0x28`/`0x29`. | trailing `else` |
| D5 | Link statistics assumes exactly 8 UART data bits — `self.payload[1][7]` raises `IndexError` with `data_bits < 8`. | `LINK_STATISTICS` branch |
| D6 | Frame parser state is initialised in three places (class body, `__init__`, `reset()`); any new field must be added three times or go stale between frames. | `crsf/pd.py` |
| D7 | Length annotation is mislabelled: it prints `Num of bytes succeeding: len-2` (the payload length) while `len` itself counts type+payload+CRC, and no total/payload span is annotated. | `count == 1` |
| D8 | Negative-signed values print as `-0dB`; link-statistics units (`dB`, `%`, mW) come straight from raw enum indexes without validation. | link statistics branch |
| D9 | No annotation row separation: errors share row `Normal` with data, and class `1` (`text-error`) is declared but never emitted. | `annotation_rows` |
| D10 | No tests, no CI, so none of the above is caught. | repository |

**libsigrokdecode contract (verified in libsigrokdecode 0.5.3 and master sources)** — this is the one
architectural question worth settling before writing code:

- `api_version` must be exactly `3` or the decoder is rejected at load (`decoder.c`, "Only PD API version 3
  is supported").
- The per-stack worker thread calls `decode()` with **no arguments** (`instance.c`, `PyObject_CallMethod(...,
  "decode", NULL)`). That path is for the lowest-level decoder.
- A **stacked** decoder like this one is driven by its parent's `put()`: `type_decoder.c` calls the child's
  `decode(ss, es, data)` with three arguments when the parent emits a Python object output.

So keeping `def decode(self, ss, es, data)` **is correct** for a stacked PD with `api_version = 3`; it is
what in-tree uart-stacked decoders do (`lin`, `modbus`, `dmx512`). There is no `wait()`-loop port to do. What
we must not do is call `super().__init__()` from the PD (it is not part of the contract) or rely on any
attribute the C base class does not provide.

Also verified: extra Python modules inside the decoder directory are supported and used in-tree
(`decoders/*/lists.py`, `parts.py`, `protocoldata.py`), so splitting the implementation is safe.

## 3. References

- TBS CRSF specification (single source of truth): `https://github.com/tbs-fpv/tbs-crsf-spec` → `crsf.md`.
  Frame construction, device address table, CRC8 (poly `0xD5`, init `0x00`, no reflection, no final XOR,
  over type..last payload byte), and per-type payload layouts.
- ExpressLRS `src/lib/CrsfProtocol/crsf_protocol.h` for the enum values, payload sizes and channel scaling
  actually used by ELRS hardware (`CRSF_CHANNEL_VALUE_MIN 172`, `_1000 191`, `_MID 992`, `_2000 1792`,
  `_MAX 1811`).
- libsigrokdecode sources for the PD API (`decoder.c`, `instance.c`, `type_decoder.c`) and the in-tree
  `uart`, `lin`, `modbus` decoders as style/behaviour references.

## 4. Target architecture

```
crsf/__init__.py          unchanged apart from importing pd
crsf/pd.py                Decoder: uart packet handling, framing, dispatch, annotation rows
crsf/addresses.py         device address -> name/abbreviation table (incl. 0x00 broadcast)
crsf/frames.py            frame type -> FrameSpec(name, abbrev, header kind, payload size(s), phase,
                          handler name, decoded|recognised-only)
crsf/crc8.py              CRC8/DVB-S2 table + crc8(data) and a self-test vector
crsf/fields.py            typed field readers: u8/i8/u16/i16/u24/i24/u32/i32, string, bit fields,
                          plus unit formatters (dBm, %, m/s, cm, deg, µs) and sign-safe formatting
crsf/payloads/*.py        one module per frame family, each exposing
                          decode_<family>(ctx) -> list[Ann], pure functions over bytes + spans
tests/...                 see section 7
```

### 4.1 Framing layer (`crsf/pd.py`)

A single explicit state machine, replacing `count`/`len_byte`/`sync_byte`/`payload`:

```python
class State:
    SYNC, LENGTH, TYPE, PAYLOAD = range(4)
```

- **SYNC**: a byte is a sync byte if it is any address in `addresses.ADDRESSES` (or `0x00`). Annotate the
  direction (e.g. `To FC (0xC8)`). Any other byte at this state is *skipped* with a low-severity `Junk byte`
  annotation at verbose level only; it must not reset or consume the next byte.
- **LENGTH**: require `2 <= len <= 62`. Out of range ⇒ emit `Invalid frame length` (class `error`),
  reset, and **re-feed the current byte at SYNC** so a frame starting there is not lost.
- **TYPE**: look the byte up in `frames.FRAMES`. Unknown type ⇒ collect-and-discard for `len-2` bytes,
  then annotate the whole frame once as `Type 0xNN (unknown, N payload bytes)` and reset. Never
  byte-resync inside a frame.
- **PAYLOAD**: collect until `len` bytes after the length field have arrived (type + payload + CRC inclusive).
  Byte spans come from `min(bit[1] for bit in bits)` / `max(bit[2] for bit in bits)`, never from
  `bits[0]`/`bits[7]`, so any `data_bits` from 5 to 9 works.
- **Frame end**: split `payload`, `crc_field`; compute `crc8(type .. last payload byte)`; emit
  `CRC ok (0xNN)` (class `checksum`) or `CRC error (expected 0xNN, got 0xMM)` (class `error`). On CRC error
  the payload annotations are still emitted, tagged as suspect, and the parser resets.
- Broadcast vs extended header is decided by the type byte (`>= 0x28` ⇒ two routing bytes, per
  `CRSF_FRAME_LENGTH_EXT_TYPE_CRC`); the frame layer strips `dest`/`origin` and passes them to the handler.
- A single `_reset_frame()` helper is the only place frame state is initialised, and `__init__`/`reset()`
  both call it (fixes D6).

### 4.2 Handler registry

`frames.FRAMES` is the single source of truth for both dispatch and documentation:

```python
FrameSpec(0x16, 'CRSF_FRAMETYPE_RC_CHANNELS_PACKED', 'RC chan', HEADER_BROADCAST,
          payload_sizes=(22,), handler='rc_channels_packed', phase=2,
          summary='16 channels, 11 bit each, little endian')
```

A test (section 7) asserts that every entry either names an importable handler or is explicitly marked
`recognised_only=True`, so the matrix cannot drift.

### 4.3 Annotations and rows

The current two classes are replaced by a documented set (ids are part of the user-visible contract, so this
is a one-time, changelogged change):

| id | class | row | content |
| --- | --- | --- | --- |
| 0 | `frame` | Frame | whole frame span, `0xC8 24 bytes 0x16 RC chan` |
| 1 | `address` | Frame | `To FC (0xC8)` |
| 2 | `type` | Frame | `RC channels packed (0x16)` |
| 3 | `length` | Frame | `len 24 (type+payload+crc), payload 22` |
| 4 | `route` | Frame | extended header only: `dest FC (0xC8), origin RX (0xEC)` |
| 5 | `field` | Payload | one annotation per decoded field, with units |
| 6 | `checksum` | Checksum | `CRC ok (0x93)` / `CRC error (…)` |
| 7 | `warning` | Errors | invalid length, unknown type, truncated frame, unmapped enum |
| 8 | `error` | Errors | junk byte, CRC mismatch |
| 9 | `direction` | Frame | `Direction: RX (uart rx channel)`, M7's `rxtx_labels` |

Rows: `Frame (0,1,2,3,4,9)`, `Payload (5)`, `Checksum (6)`, `Errors (7,8)`. Annotation levels: the detailed
field annotations are verbose level 0 only, the concise summary verbose level 1, so PulseView's "show
verbose" toggle still works.

### 4.4 Outputs and options (decided and built in M7)

- `outputs = ['crsf']` with a python output put per frame: `[type, addr, dest, origin, payload_bytes,
  crc_ok]`. Rationale: lets users stack their own payload decoder, and lets tests assert on typed data
  rather than strings. Costs one extra declared output; the PD stays usable as a leaf. The put is a
  `frames.Frame` namedtuple on the span of the whole frame, so the record and the whole-frame annotation
  agree on where a frame starts and ends.
- Options: `validate_crc` (yes/no, default yes), `field_units` (`raw` / `both` / `engineering`, default
  `both`), `channel_index_base` (0/1, default 1), `payload_bytes` (yes/no, default no — annotate the raw
  payload bytes one per byte region), `rxtx_labels` (yes/no, default yes — label frames RX/TX using the
  `uart` `rxtx` field when both directions are decoded).
- Where the spec conflicts with ExpressLRS (`0x10` = VTX telemetry in TBS vs OPENTX sync in ELRS), the
  handler disambiguates on payload length and says which interpretation it used.

## 5. Frame coverage matrix

`header`: B = broadcast (short), X = extended (dest+origin after type). `payload` excludes sync, length,
type, routing bytes and CRC. Lengths marked *verify* are from a single source and must be confirmed against
the spec section before the handler's length assertion is frozen.

### 5.1 Broadcast frames

| Type | Name | Payload | Fields to annotate | Phase |
| --- | --- | --- | --- | --- |
| `0x02` | GPS | 15 | lat/lon (deg), groundspeed (km/h), heading (deg), altitude (m, −1000 offset), satellites | 4 |
| `0x03` | GPS time | 9 *verify* | year, month, day, h, m, s, ms | 6 |
| `0x06` | GPS extended | 20 | fix type, N/E/V speed (cm/s), accuracies, ellipsoid altitude, h/v DOP | 6 |
| `0x07` | Vario | 2 | vertical speed (cm/s) | 4 |
| `0x08` | Battery sensor | 8 (+1 opt) | voltage (V), current (A), capacity (mAh), remaining (%), sensor id | 4 |
| `0x09` | Baro altitude & vspeed | 3 or 4 | packed altitude (m, MSB-selectable scale), vertical speed (log packed byte, or ExpressLRS linear cm/s) | 4 |
| `0x0A` | Airspeed | 2 | speed (km/h) | 6 |
| `0x0B` | Heartbeat | 2 *verify* | origin address | 6 |
| `0x0C` | RPM | 1+3n | source id, RPM values (signed, reverse rotation) | 6 |
| `0x0D` | Temperature | 1+2n | source id (0xEC RX, 0xEE TX), values (°C) | 6 |
| `0x0E` | Voltages | 1+2n | source id, cell voltages (V) | 6 |
| `0x0F` | Discontinued | — | recognised, not decoded | 6 |
| `0x10` | VTX telemetry *or* OpenTX sync | 5 / 10 | disambiguated by length; power (dBm), frequency (MHz), pit mode, or refresh rate/lag/interval | 6 |
| `0x11` | Barometer | 8 | pressure (Pa), temperature (°C) | 6 |
| `0x12` | Magnetometer | 6 | field X/Y/Z (mG) | 6 |
| `0x13` | Accel/gyro | 18 *verify* | sample time, gyro XYZ (dps), accel XYZ (g), gyro temp | 6 |
| `0x14` | Link statistics | 10 | uplink rssi1/2 (dBm), LQ (%), SNR (dB), antenna, RF mode (Hz), TX power (mW), downlink rssi/LQ/SNR | 3 |
| `0x15` | Link statistics repeater | 10 | same as `0x14`, labelled repeater | 3 |
| `0x16` | RC channels packed | 22 | 16 × 11 bit → raw + µs | 2 |
| `0x17` | Subset RC channels packed | variable | starting channel, resolution config (10–13 bit), digital switch flag, channels | 2 |
| `0x18` | RC channels packed 11 bit (unused) | 22 | same as `0x16`, marked deprecated | 2 |
| `0x1C` | Link statistics RX | 5 or 7 | rssi, rssi %, LQ, SNR, rf power, ant2 rssi, active antenna | 3 |
| `0x1D` | Link statistics TX | 6 or 8 | rssi, rssi %, LQ, SNR, rf power, fps, ant2 rssi, active antenna | 3 |
| `0x1E` | Attitude | 6 | pitch, roll, yaw (deg from 100 µrad LSB) | 4 |
| `0x1F` | MAVLink FC | 9 | airspeed, base mode flags, custom mode, autopilot type, firmware type | 6 |
| `0x21` | Flight mode | ≤16 | null-terminated string | 4 |
| `0x22` | ESP_NOW race messages | 52 | seat position, current lap, lap times, free text | 6 |
| `0x23` | GPS home | 10 | lat/lon (deg), altitude (m, −1000 offset) | 4 |
| `0x27` | Reserved | — | recognised, not decoded | 6 |

### 5.2 Extended header frames

| Type | Name | Payload after routing | Fields to annotate | Phase |
| --- | --- | --- | --- | --- |
| `0x28` | Device ping | 0 | target address (broadcast or specific) | 5 |
| `0x29` | Device info | 46 | device name, serial, hardware id, firmware id, parameters total, parameter version | 5 |
| `0x2B` | Parameter settings entry | 2 + 1..56 | parameter number, chunks remaining, data type (+hidden bit), name, value/units/options, min/max/default, string/folder/command payloads | 5 |
| `0x2C` | Parameter read | 2 | parameter number, chunk | 5 |
| `0x2D` | Parameter write | 2+n | parameter number, value bytes, decoded value by type | 5 |
| `0x2E` | ELRS status (vendor) | variable *verify* | good/bad packet counts, flags — labelled vendor extension | 6 |
| `0x32` | Direct command | 2+n | command id and subcommand decoded per command group (`FC`, `VTX`, `OSD`, `LED`, `general`, `crossfire`, `screen`, `flow control`), ACK frames | 5 |
| `0x34` | Logging | variable *verify* | origin/dest, raw payload | 6 |
| `0x3A` | Remote related | variable *verify* | `0x3A.0x10` CRSF shot timing correction; other sub-ids reserved | 6 |
| `0x3C` | Game | variable *verify* | raw payload | 6 |
| `0x7A` | MSP request | 6 | msp sequence, payload | 6 |
| `0x7B` | MSP response | 56 | msp sequence, payload (58-byte chunked) | 6 |
| `0x7C` | MSP write | 6 | msp sequence, payload | 6 |
| `0x7D` | Displayport command | variable *verify* | raw payload | 6 |
| `0x80` | ArduPilot passthrough | variable | raw payload | 6 |
| `0x88` | Rotorflight telemetry envelope | variable | raw payload | 6 |
| `0xAA` | MAVLink envelope | variable | raw payload | 6 |
| `0xAC` | MAVLink system status sensor | variable *verify* | raw payload | 6 |

Phase 6 envelopes are "annotate and pass through": name, routing, length and hex payload. Decoding the inner
protocol is explicitly out of scope.

## 6. Milestones

Each milestone is independently shippable, and each ends with `python3 -m pytest` green.

### M0 — Test harness, CI and capture baselines

The gate for everything else. Today there is no way to run the decoder outside PulseView.

- [x] `tests/fake/sigrokdecode/__init__.py`: minimal stand-in for the C base class (it is the package
  `__init__.py` because `import sigrokdecode` needs it).
  - Class-level defaults (`options`, `samplerate`, `samplenum`, `matched`, `metadata`) because the PD's
    `__init__` never calls `super().__init__()`; per-instance containers created lazily with
    `self.__dict__.setdefault`.
  - `register(output_type, proto_id=None)` returns incrementing ids, `put(ss, es, oid, data)` records
    `(ss, es, oid, data)` and **validates** the annotation class id against the PD's declared
    `annotations`, so a wrong id fails a test instead of a user's session.
  - `has_channel()` returns True; `OUTPUT_*` constants present; `SamplerateError`/`ChannelError` subclasses.
- [x] `tests/harness.py`:
  - `run(decoder_cls, packets, options=None)` → `Decoder` instance + recorded annotations, normalised to
    `[(ss, es, class_id, text)]` with the longest text chosen.
  - `uart_packets(data: bytes, baudrate=115200, samplerate=400_000_000, data_bits=8)` → the exact packet
    stream `uart` produces: `('STARTBIT', rxtx, [])`, `('DATA', rxtx, (value, [ [bit, ss, es], ... ]))`,
    `('STOPBIT', rxtx, [])`, with lsb-first bit order and monotonic sample numbers.
  - `frame(addr, ftype, payload, crc=None, dest=None, origin=None)` → bytes, computing a correct CRC by
    default and allowing a deliberately wrong one.
- [x] `tests/sr_capture.py`: read a `.sr` bundle (`metadata` + `logic-1-1`), parse `samplerate` and
  `unitsize`, extract one probe's bits, and sample UART bytes at a given baud rate (float samples-per-bit
  with midpoint sampling). This is what makes the committed captures usable as regression tests.
- [x] `tests/test_captures.py`: assert the exact decoded annotations for both captures — the golden values
  from section 2. This locks in today's working behaviour before anything is refactored.
- [x] `tests/conftest.py`: puts `tests/fake` on `sys.path` before the decoder is imported.
- [x] `.github/workflows/ci.yml`: Python 3.9–3.13 matrix → `python -m compileall crsf tests`,
  `python -m pytest -q`; a separate `sigrok-integration` job installing `sigrok-cli`/`libsigrokdecode` via
  apt, copying `crsf/` into a temp decoders dir, and running the two captures at 115200
  (`-P 'uart:rx=0:baudrate=115200,crsf'`; one `-P` argument per stack, since separate `-P` flags do not
  stack in sigrok-cli 0.7.2), marked `continue-on-error: false` once green.
- [x] `.gitignore` for `__pycache__/`, `*.pyc`, `.pytest_cache/`, `*.egg-info/`.

Acceptance: CI green on all Python versions; capture tests reproduce the values in section 2 exactly;
`pytest` runs with no sigrok installation present.

### M1 — Framing correctness

- [x] `crsf/addresses.py`: full device address table (broadcast, cloud, USB, BT/WiFi, VRX, NAT range,
  OSD, ESCs 1–8, current sensor, GPS, blackbox, FC, race tag, VTX, RC, repeater RX/TX, TX module, ELRS Lua)
  with long/short names.
- [x] `crsf/crc8.py`: table-driven DVB-S2 CRC8, `crc8(bytes) -> int`, plus the published table as a
  module-level constant so tests can compare against the spec table directly.
- [x] Rewrite the framing state machine (`State.SYNC/LENGTH/TYPE/PAYLOAD`), extended-header awareness,
  `_reset_frame()`, re-feed-on-error semantics, and the CRC annotation.
- [x] Emit `warning`/`error` classes for invalid length, unknown type, truncated frame and CRC mismatch;
  fill the `Frame`/`Errors` rows (fixes D2, D4, D7, D9).
- [x] Byte spans from bit spans so `data_bits` 5–9 works (fixes D5).
- [x] `crsf/fields.py`: typed readers and sign-safe formatters (fixes D8's `-0dB`).
- [x] Keep the two implemented payload decoders working through the new registry (D1, D3, D6).

Tests: `test_crc8.py` (known-answer vectors taken from the spec's table and from both captures; empty input;
single-bit-flip detection), `test_framing.py` (valid/invalid length, junk bytes between frames, unknown type
consumed silently, extended header routing, CRC error still annotates payload but flags it, truncated frame
at end of capture, resync after error *without* losing a frame that starts at the erroring byte),
`test_spans.py` (monotonic ss ≤ es for every annotation; per-byte spans derived from 7-bit and 8-bit uart
data).

Acceptance: no `IndexError`/`AttributeError` for any `data_bits`; a stream of garbage produces only
`Junk byte`/`warning` annotations; both captures still match the M0 goldens.

### M2 — RC channels family (`0x16`, `0x18`, `0x17`)

- [x] Extract to `crsf/payloads/rc_channels.py`: `unpack_11bit_channels(payload) -> [int]`,
  `ticks_to_us(v) -> float` using the spec's `(v - 992) * 5 / 8 + 1500`, and channel range flags
  (below `172`, above `1811`, unreachable `0`, failsafe-ish `1811`).
- [x] Annotate per channel: `Ch 1: 1499us (990)`, 1-based numbering by default, `raw`/`both`/`engineering`
  honoured.
- [x] Subset frames (`0x17`): resolve the starting channel, resolution config and digital switch bits; skip
  gracefully when the payload does not divide evenly.
- [x] Cross-check per-channel spans so each annotation covers exactly its 11 bits (partially across byte
  boundaries).

Done as `unpack_channels(bits, resolution)` (leaving a partial channel out), `subset_scale()` /
`subset_ticks_to_us()` for the 0x17 `x * S + 988` conversion and `channel_flags()`. The range flags compare
pulse widths, not raw ticks, so a 10 to 13 bit subset channel is judged on the same scale as an 11 bit one.
`field_units` and `channel_index_base` are read from `self.options` when present; declaring them as decoder
options is still M7's. `0x18` is decoded through the same packed path with the 0x17 conversion, as its
section of the spec says.

Tests: `test_rc_channels.py` — the committed `0x16` frame's 16 values as a golden vector, a synthetic
all-centre frame (all 992), extremes (`0`, `172`, `1811`), 16-channel bit-exactness against an independent
reference unpacker written in the test file, `0x17` synthetic frames at 10/11/12/13 bits per channel, and a
frame whose payload is one byte short (warning, no exception).

### M3 — Link statistics family (`0x14`, `0x15`, `0x1C`, `0x1D`)

- [x] `crsf/payloads/link_stats.py` with the four variants, each validating its lengths (`10`, `10`,
  `5|7`, `6|8`) and annotating rssi as `-46dBm`, LQ as `100%`, SNR as `14dB`.
- [x] Decode `rf_profile` and `tx_power` through their enums (spec order, unknown index labelled
  `unknown (5)`), noted as TBS vs ELRS ordering where they differ.
- [x] Label `0x15` as repeater and `0x1C`/`0x1D` as RX/TX side.

Done as `decode(frame_type, data)` returning `Field(offset, size, text)` entries and `(offset, texts)`
warnings, so `pd.py` only maps each offset to its byte span and the four frame types need nothing beyond a
one line `decode_<handler>` each. The layout decides how much is decoded: a payload between two accepted
sizes decodes the smaller one and reports `(+1 trailing byte)`, a payload shorter than the smallest one
decodes nothing and warns. `0x1D`'s frame rate counts ten frames per second per unit, and the antenna byte
is reported one-based. Unmapped enum indexes are labelled `unknown (n)` in their own field but are *not*
warned about: the RF profile in the committed ELRS capture is index `4`, past the TBS table's `150fps`,
because ELRS writes its own air rate index into that byte, so an `Errors` entry on every valid ELRS frame
would be noise. The label carries the information instead, and the existing rule that a valid frame
annotates no warning still holds.

Tests: `test_link_stats.py` — the committed `0x14` frame as a golden vector, the 5-byte and 6-byte legacy
`0x1C`/`0x1D` forms, an unknown enum index, and a payload one byte too long (annotation still emitted,
warning added, extra bytes shown as `+1 trailing byte`).

### M4 — Core telemetry (`0x02`, `0x07`, `0x08`, `0x09`, `0x1E`, `0x21`, `0x23`)

- [x] One module per family or one `telemetry.py` with a handler per type, all using `fields.py` readers.
- [x] Units: lat/lon in degrees (7 decimals from `/1e7`), altitude in m relative to the −1000 m offset,
  attitude in degrees from 100 µrad LSB, battery V/A/mAh/%.
- [x] `0x21` flight mode: null-terminated string, truncated/invalid UTF-8 replaced rather than raising.

Tests: `test_telemetry.py` — one table-driven case per type with a hand-computed expected annotation list
(including negative altitude below the offset, south/west coordinates, full-scale attitude, empty flight-mode
string, and a 32-byte string that exceeds the documented maximum).

Done as one module, `crsf/payloads/telemetry.py`, with `decode(frame_type, data)` returning the same
`Field`/warnings pair as `link_stats`, so `pd.py` maps payload offsets to sample spans once for both
families and the seven types share a single `telemetry` handler that dispatches on the frame type. The
length rules are now `crsf/payloads/__init__.py`, because `0x08` (8 or 9) and `0x09` (3 or 4) have the same
two-size layouts as `0x1C` and `0x1D`; `pd.py` also covers the whole byte range of a field (`size` bytes
from `offset`) instead of its first byte, which multi-byte telemetry readings need. `0x09` is three bytes in
the specification, with a logarithmically packed vertical speed byte, and four in ExpressLRS, with a linear
`int16`; both are accepted and the payload length selects the encoding, so the registry documents `(3, 4)`
rather than the `(2, 4)` guessed above. `0x21` decodes to `(empty)` when it holds only the terminator, and
warns past the 16 bytes the specification gives it instead of truncating.

### M5 — Extended header / remote configuration (`0x28`, `0x29`, `0x2B`, `0x2C`, `0x2D`, `0x32`)

- [x] Routing annotations for every extended frame (`dest`/`origin` names + short names).
- [x] `0x29`: name, serial, hardware id, firmware id, parameters total, parameter version; name truncated at
  the null terminator.
- [x] `0x2B`: chunk header, data type table (uint8/int8/uint16/int16/uint32/int32/uint64/int64/float/
  text selection/string/folder/info/command/VTX/out-of-range), hidden bit, and the type-specific payload
  (`value`, `units`, `min`/`max`/`default`, selection options, folder children). Multi-chunk accumulation by
  parameter number, so a split parameter is annotated once at the end, not per chunk.
- [x] `0x2C`/`0x2D`: parameter number, chunk, and for writes the value decoded per the type last seen for
  that parameter (falling back to raw bytes when unknown).
- [x] `0x32`: command/subcommand ids per group, and ACK status values (`0x00` ready, `0x01`/`0x02`/`0x03`
  timeouts/errors per spec).

Tests: `test_rcs.py` — synthetic device info, a single-chunk parameter entry of each data type, a 3-chunk
parameter reassembly, a write before any read (raw fallback), unknown data type, and a command ACK.

Done as one module, `crsf/payloads/rcs.py`, which keeps the `Field`/warnings interface of the other
families for the two fixed layouts (`0x29` and `0x2C`) and adds three entries for the ones that are not:
`decode_entry(number, body)` returns the `ParamInfo` a `0x2B` entry gives about a parameter (type, name,
decimal point, selection options), `decode_write(data, info)` reads a `0x2D` value through it, and
`decode_command(data, prefix)` returns the `Checksum` of the command CRC as well as the fields, because a
`0x32` frame carries a second CRC inside the payload of an already checked frame. `pd.py` keeps two
capture-spanning dicts, `param_chunks` and `param_info`, initialised in `_reset_state()` rather than
`_reset_frame()` and cleared by `reset()`; `param_chunks` accumulates the `0x2B` bodies of one parameter in
arrival order, since a chunk frame carries the count of chunks still to come instead of a chunk index, and
the entry is decoded and annotated once, when that count reaches zero. The assembled parameter spans the
frames its chunks arrived in, so its annotations run from the first byte of its first chunk to the last byte
of its last one. The routing bytes are now kept in the frame state (`self.destination`, `self.origin`) so the
`0x28` handler can name its target and the `0x32` handler can cover them in the command CRC.

Two spec findings changed the checklist above. The current specification's command ACK carries an `Action`
byte (`0x00` = not executed, `0x01` = the target already took action) and a null terminated information
string, not the `0x00`/`0x01`/`0x02`/`0x03` ready/timeout codes the plan expected, so those are what the
decoder names; the `READY`/`START`/`PROGRESS`/`CONFIRMATION_NEEDED`/`CONFIRM`/`CANCEL`/`POLL` values belong
to the `COMMAND` parameter type and are decoded in `0x2B` and `0x2D`. The deprecated integer types (`0x00`
to `0x07`, which the specification suggests replacing with `FLOAT` and does not give a payload for) are read
with the `FLOAT` layout at their own width, which is what a device that still sends them does; a receiver
that sends something else there degrades to the `Name` field plus a hex `Data` field. `0x2B` parameter `0`
is the root folder, so its children list is what links the rest of the tree.

`0x34` logging is declared with a short header by the specification even though it is above `0x28`, which
the type-based header rule gets wrong; M6 owns it.

### M6 — Remaining telemetry and envelopes

- [x] `0x03`, `0x06`, `0x0A`, `0x0B`, `0x0C`, `0x0D`, `0x0E`, `0x11`, `0x12`, `0x13`, `0x1F`, `0x22`,
  `0x27`, `0x0F`, `0x2E`.
- [x] Envelopes: `0x7A`, `0x7B`, `0x7C`, `0x7D`, `0x80`, `0x88`, `0xAA`, `0xAC`, `0x34`, `0x3A`, `0x3C` —
  routing + length + hex payload, explicitly marked "inner protocol not decoded".
- [x] Whatever is not decoded is `recognised_only=True` in `frames.py` and annotated as such, so no type is
  silently mislabelled.

Tests: `test_telemetry_extra.py`, `test_envelopes.py` — one case per type, plus the coverage test below.

Done as two modules. `crsf/payloads/sensors.py` decodes the broadcast types through the same
`decode(frame_type, data)` and `Field` interface as the other families, with two shapes beyond the documented
lengths: the repeated readings of `0x0C`/`0x0D`/`0x0E` are validated per repetition, so any count fits, and
the `0x2E` ELRS status has no fixed length because its last field is a null terminated warning message.
`crsf/payloads/envelopes.py` decodes the two prefixes CRSF defines itself — the MSP sequence number of
`0x7A`/`0x7B`/`0x7C` and the `0x3A` sub-id, whose `0x10` handset timing correction is a big endian rate in
hertz and an offset in tenths of a microsecond — and shows every other payload byte as hex, marked
`(inner protocol not decoded)`.

Three things the specification settled that the checklist did not. The `0x11` barometer temperature is a
signed 32 bit centidegree count, not the 16 bit field the plan guessed, which is what makes the frame the
eight bytes it is. `0x12` stores three times the milligauss value, so the display divides by three, and
`0x13` scales its gyro by `INT16_MAX / 2000` degrees per second and its accelerometer by `INT16_MAX / 16` g.
`0x1F` leaves the airspeed unit undefined, so it is annotated as a raw count next to the MAVLink mode,
autopilot and vehicle type ids, which are printed as ids rather than as a copy of the MAVLink tables.

The short header of `0x34` is now a property of the registry rather than of the type byte: `frames.is_extended()`
answers from the `header` of a listed `FrameSpec` and falls back to the `0x28` threshold only for an unlisted
type, so logging is framed as broadcast and an unknown type above `0x28` stays extended. The test harness
`frame()` builder takes the same choice as an `extended` keyword, which its caller passes for `0x34`.

`recognised_only` types are no longer silent: `pd.py` annotates the payload row with
`<name> payload not decoded (N bytes)`, so an unhandled `0x0F`, `0x10` or `0x27` frame says so instead of
showing a bare frame. `0x10` stays recognised only, because the TBS VTX layout and the ExpressLRS OpenTX sync
layout need the length-based disambiguation section 4.4 describes before it can be decoded honestly.

### M7 — Outputs, options, hardening

- [x] The stacked output (`outputs = ['crsf']`) as described in 4.4, with a test that stacking receives
  one typed record per frame in sample order.
- [x] Options (`validate_crc`, `field_units`, `channel_index_base`, `payload_bytes`, `rxtx_labels`) and their
  effect on annotations, each covered by a test.
- [x] `tests/test_robustness.py`: 5,000 pseudo-random byte streams (fixed seeds) never raise, never produce
  `ss > es`, and always recover a valid frame embedded after ≤ 8 bytes of garbage; plus a truncated-frame
  and a max-length (62) frame case.
- [x] `tests/test_decoder_api.py`: `api_version == 3`, `id == 'crsf'`, `inputs == ['uart']`,
  `annotation_rows` only reference declared annotation ids, every `put()` class id is declared, and
  `frames.FRAMES` has no duplicate types or ids.
- [x] `tests/test_frames_coverage.py`: every type in `frames.FRAMES` is either `recognised_only` or maps to
  an importable handler whose payload-length assertion matches the declared `payload_sizes`; and every type
  listed in section 5 of this plan appears in `frames.FRAMES`. This is the test that keeps the matrix honest.

Done as `crsf/pd.py` plus five new test files: `tests/test_options.py` and `tests/test_protocol_output.py` for
the options and the record, `tests/test_robustness.py` for the noise, and the two contract tests
`tests/test_decoder_api.py` and `tests/test_frames_coverage.py`. The output is put from `_end_frame()` as a
`frames.Frame` namedtuple, so it is one record per complete frame whether or not the type has a payload
decoder, and junk and truncated frames produce none. Two findings changed the checklist.

There is no `OUTPUT_PROTO` in the protocol decoder API: the output a decoder stacks on is
`srd.OUTPUT_PYTHON`, registered in `start()` next to `srd.OUTPUT_ANN`, and `outputs = ['crsf']` is what makes
the decoder appear as a parent in the stack. That is what section 4.4 asked for, under the API's own name.

Options are declared as a tuple of `{'id', 'desc', 'default', 'values'}` dicts, which is what
libsigrokdecode's `get_options()` reads in both 0.5.3 and master: the attribute must pass `PyTuple_Check`, a
`values` list needs a `default` and must itself be a tuple, and every value must have the default's type. The
keyed shorthand this milestone first tried (`{id: (description, values)}`) is not a form any released version
accepts, and the `sigrok-integration` CI job proved it: libsigrokdecode 0.5.3 rejected the decoder with
`options attribute is not a tuple` before a single byte was decoded. At runtime `srd_inst_option_set()`
replaces the class tuple with a **dict of the selected values** on the instance, so `self.options['validate_crc']`
is how a decoder reads one — which is what the M2 channel options were already doing, and what `_option()`
does now, falling back to the declared default when a decoder was never handed the dict. The tests' stand-in
for the C base class builds that dict with the same checks `get_options()` makes, so a declaration the real
loader would reject fails a test instead of a user's session. Channel numbering and units keep working through
the declared `field_units` and `channel_index_base` options, and `validate_crc = no` annotates the checksum byte
as `CRC not validated (0xNN)` and puts `crc_ok = None` in the record, so "not checked" is never reported as
"correct".

`rxtx_labels` adds the `direction` annotation class (id 9) on the address byte rather than appending RX or TX
to the frame summary: the summaries the M0 to M6 goldens pin stay byte for byte the same, a session that
decodes one direction is still told which one it is, and the label appears in the `Frame` row where a user
looking for it will think to look. Frames whose `uart` parent does not supply an `rxtx` field are left
unlabelled rather than guessed at.

The `sigrok-integration` job now decodes the RC capture with `payload_bytes=yes:channel_index_base=0` and the
link capture with `validate_crc=no`, and checks the three annotations those options change. That is what caught
the first, wrong option declaration before it could reach a user, and it keeps the declaration shape and the
option path verified against the real libsigrokdecode rather than only against the stand-in.

### M8 — Docs and release hygiene

- [ ] Rewrite `README.md`: what is supported (per-type table), install (copy `crsf/` to the decoders dir),
  how to stack on `uart`, the 115200/420000 baudrate caveat with evidence from the captures, annotated
  screenshot, and how to run the tests.
- [ ] `AGENTS.md`: refresh the "current gaps" section — it describes the pre-plan state.
- [ ] `CHANGELOG.md`: one-time breaking note for the annotation class/row renumbering and 1-based channels.
- [ ] `LICENSE`: GPL-2.0-or-later text, matching the headers already in `crsf/*.py`.
- [ ] Delete the stale TODO block at the top of `crsf/pd.py`; keep `RX`/`TX` only if used by `rxtx_labels`.

## 7. Test plan summary

| File | Kind | What it protects |
| --- | --- | --- |
| `tests/fake/sigrokdecode/` | harness | runs the PD without libsigrokdecode |
| `tests/harness.py`, `tests/sr_capture.py` | harness | packet + capture plumbing |
| `test_crc8.py` | unit | CRC8/DVB-S2 correctness against the spec table |
| `test_framing.py` | unit | sync/length/type/CRC/resync state machine |
| `test_spans.py` | unit | annotation sample spans and ordering |
| `test_rc_channels.py` | unit | `0x16`/`0x17`/`0x18` bit unpacking and µs scaling |
| `test_link_stats.py` | unit | `0x14`/`0x15`/`0x1C`/`0x1D` layouts incl. legacy lengths |
| `test_telemetry.py`, `test_telemetry_extra.py` | unit | one case per broadcast telemetry type |
| `test_rcs.py` | unit | `0x28`/`0x29`/`0x2B`/`0x2C`/`0x2D`/`0x32`, chunk reassembly |
| `test_envelopes.py` | unit | passthrough frames name their inner protocol only |
| `test_captures.py` | golden | the two committed `.sr` captures, end to end |
| `test_options.py` | unit | each declared option and what it changes in the annotations |
| `test_protocol_output.py` | unit | the `crsf` python output, one record per frame |
| `test_robustness.py` | property/fuzz | no exceptions, no desync on arbitrary input |
| `test_decoder_api.py`, `test_frames_coverage.py` | contract | PD contract and frame-matrix completeness |
| CI `sigrok-integration` | integration | real sigrok-cli run on the captures (skipped if unavailable) |

Conventions: pytest only, no new runtime dependencies (the decoder stays stdlib-only); every test states the
frame bytes it feeds, so a failing test shows the vector directly; fixtures are built with `harness.frame()`
rather than pasted hex where the payload matters, and pasted hex where the exact bytes are the point.

## 8. Risks and decisions

- **Annotation id renumbering** breaks stored PulseView sessions and any downstream text matching. Accepted;
  one-time, documented in `CHANGELOG.md`, and the mapping table above keeps the diff reviewable.
- **Spec vs ExpressLRS drift** (`0x10`, RF-mode and TX-power enums, `0x09` length, battery sensor id,
  `0x1C`/`0x1D` extensions). Handlers accept every documented length, prefer length-based disambiguation,
  and label unknown enum values instead of guessing. Plan review pass against `crsf.md` before each family's
  handler is frozen.
- **Payload-length uncertainty** on the exotic types (marked *verify*): the handler asserts the documented
  length as a *warning* rather than a hard error, so a newer firmware sending extra fields still decodes
  (the spec explicitly says extra trailing fields must be tolerated).
- **Harness fidelity**: the fake `sigrokdecode` must not diverge from the C base class. Mitigation: the
  optional `sigrok-integration` CI job exercises the real thing on both captures on every PR.
- **UART layer ownership**: framing bugs caused by the host's UART options (wrong baud, inverted signal)
  will surface as huge junk-byte counts. Mitigation: annotate the first N junk bytes verbosely and mention
  baudrate/probe in the README.

## 9. Definition of done

1. Every type in section 5 is either fully decoded or explicitly `recognised_only`, enforced by
   `test_frames_coverage.py`.
2. CRC is validated and reported for every frame; no frame corrupts the parse of the next one.
3. `pytest` is green on Python 3.9–3.13 with no sigrok installed, and the integration job is green in CI.
4. Both committed captures reproduce their golden annotations, including the CRC result.
5. `README.md` lists supported frames and the correct baudrate for the sample captures; `CHANGELOG.md`
   records the annotation-table change.
