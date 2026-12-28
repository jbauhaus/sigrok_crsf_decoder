# AGENTS.md

Guidance for agents working in this repository. Describes the project as it currently is, not as it should be.

## What this is

A **libsigrokdecode protocol decoder** (PulseView / sigrok-cli) for the TBS Crossfire / ExpressLRS **CRSF**
protocol. It is a stack decoder: it consumes the `uart` decoder's Python output and emits annotations.

This repo is a fork of `JamesCordell/sigrok_crsf_decoder` (last upstream commit March 2023), which itself was
unmaintained after that. `origin` is `jbauhaus/sigrok_crsf_decoder`; `main` is the working branch and
`plan.md` is the roadmap through full CRSF frame support.

## Layout

```
crsf/__init__.py                                        decoder entry point, imports Decoder from .pd
crsf/pd.py                                              Decoder: uart handling, framing, dispatch, payloads
crsf/addresses.py                                       device address table (sync bytes) with long/short names
crsf/crc8.py                                            CRC8/DVB-S2 table and crc8()
crsf/fields.py                                          typed big-endian readers and unit formatters
crsf/frames.py                                          frame type registry (FrameSpec, FRAMES, is_extended)
crsf/payloads/__init__.py                               payload decoder package, Field and the shared length rules
crsf/payloads/rc_channels.py                            0x16, 0x17 and 0x18 channel unpacking and scaling
crsf/payloads/link_stats.py                             0x14, 0x15, 0x1C and 0x1D link statistics layouts
crsf/payloads/telemetry.py                              0x02, 0x07, 0x08, 0x09, 0x1E, 0x21 and 0x23 telemetry
crsf/payloads/sensors.py                                the remaining broadcast telemetry, 0x03 to 0x22, and 0x2E
crsf/payloads/envelopes.py                              passthrough envelopes, 0x34, 0x3A, 0x3C and 0x7A-0xAC
crsf/payloads/rcs.py                                    0x28, 0x29, 0x2B, 0x2C, 0x2D and 0x32 remote control system
elrs_crsf_400Mhz_500M_single_packet_16_chan_mode_4.sr   ELRS capture: RC channels packed frame
elrs_crsf_400Mhz_500M_single_packet_link_status.sr      ELRS capture: link statistics frame
sikrok_crsf_screenshot.png                              PulseView screenshot used by README.md
README.md                                               install + usage notes
plan.md                                                 milestone plan, M0 to M7 done
tests/                                                  pytest suite, runs without libsigrokdecode
tests/fake/sigrokdecode/                                stand-in for the `sigrokdecode` module
tests/harness.py                                        decoder driver, uart packet and frame builders
tests/sr_capture.py                                     .sr bundle reader and UART sampler
tests/test_captures.py                                  golden annotations for both captures
tests/test_crc8.py                                      CRC8 table, reference and bit-flip tests
tests/test_fields.py                                    reader and formatter tests
tests/test_framing.py                                   sync/length/type/routing/CRC/resync tests
tests/test_rc_channels.py                               channel unpacking, scaling, flags and 0x17 frames
tests/test_link_stats.py                                link statistics layouts, enums and length rules
tests/test_telemetry.py                                 core telemetry layouts, scalings and string handling
tests/test_telemetry_extra.py                           remaining telemetry layouts and the 0x2E ELRS status
tests/test_envelopes.py                                 passthrough envelopes and the short header of 0x34
tests/test_rcs.py                                       device info, parameters, chunks and direct commands
tests/test_spans.py                                     annotation spans for data_bits 5-9
tests/test_options.py                                   the decoder options and their effect
tests/test_protocol_output.py                           the crsf python output, one record per frame
tests/test_robustness.py                                noise, garbage, truncated and maximum length frames
tests/test_decoder_api.py                               the PD contract the C side loads against
tests/test_frames_coverage.py                           the registry against the handlers and the plan
.github/workflows/ci.yml                                pytest matrix + sigrok-cli integration job
```

Both `.sr` files are sigrok session bundles (zip archives holding `version`, `metadata`, `logic-1-1`).
`metadata` reports sigrok 0.5.2, `samplerate=400 MHz`, `total probes=16`, `probe1` enabled, `unitsize=2`.

There is **no** build system, packaging, `CHANGELOG`, or `LICENSE` file. The
GPLv2+ boilerplate lives only in the file headers of `crsf/*.py`.

## Decoder design

Single class `Decoder(srd.Decoder)` in `crsf/pd.py`, `api_version = 3`, `inputs = ['uart']`, and one
declared output, `outputs = ['crsf']`. Metadata is declared as class attributes rather than a `metadata()`
method; libsigrokdecode still accepts this form.

`start()` registers two outputs: `self.out_ann` (`srd.OUTPUT_ANN`, id 0) and `self.out_proto`
(`srd.OUTPUT_PYTHON`, id 1). There is no `OUTPUT_PROTO` in the PD API; the python output is what another
decoder stacks on. One record, a `frames.Frame` namedtuple of `type`, `address`, `destination`, `origin`,
`payload` and `crc_ok`, is put per complete frame on the span of the whole frame, so a decoder built on this
one never parses the byte stream again. Junk and truncated frames put no record, and `crc_ok` is `None` when
the CRC was not validated.

### Options

Options are declared as a **tuple** of `{'id', 'desc', 'default', 'values'}` dicts, the only form
libsigrokdecode's `get_options()` accepts: the attribute must be a tuple, a `values` entry needs a `default` and
must be a tuple itself, and every value must have the type of the default. A dict keyed by option id is rejected
outright with `options attribute is not a tuple`, which the `sigrok-integration` CI job catches before the pytest
suite would notice.

At runtime `srd_inst_option_set()` replaces the class tuple with a **dict of the selected values**, defaults
included, on the instance, so a decoder reads `self.options['validate_crc']`. `_option()` reads that dict and
falls back to the declared default when an instance was never handed one, which is what `tests/harness.py`
relies on: `apply_option_defaults()` builds the dict the way instantiation would, because the decoder never calls
`super().__init__()`. `tests/fake/sigrokdecode.option_defaults()` makes the same checks `get_options()` does, so a
declaration libsigrokdecode would reject fails a test.

| Option | Values (default first) | Effect |
| --- | --- | --- |
| `validate_crc` | `yes`, `no` | `no` annotates the checksum byte as `CRC not validated (0xNN)` instead of checking it, keeps a bad frame out of the error row, and puts `crc_ok = None` in the record |
| `field_units` | `both`, `raw`, `engineering` | channel annotations as `1499us (990)`, `990` or `1499us`; an unknown value falls back to `both` |
| `channel_index_base` | `1`, `0` | the number of the first channel |
| `payload_bytes` | `no`, `yes` | one `Payload +N: 0xNN` annotation per payload byte, in that byte's own span |
| `rxtx_labels` | `yes`, `no` | the `direction` annotation class on the address byte, `RX` or `TX` from the `uart` `rxtx` field |

`decode(ss, es, data)` (`crsf/pd.py`) receives `(ptype, rxtx, pdata)` from the `uart` decoder. Only
`ptype == 'DATA'` is used. For those, `pdata` is `(value, bits)` where each entry of `bits` is
`[bitvalue, ss, es]`; the byte value is masked to 8 bits and its span is `min`/`max` over the bit spans, so no
annotation depends on a fixed bit index and `uart:data_bits=5..9` all work.

The framing state machine is `State.SYNC/LENGTH/TYPE/PAYLOAD` with all state initialised in one place,
`_reset_frame()`, which `__init__` and `reset()` both call:

| State | Behaviour |
| --- | --- |
| `SYNC` | any address in `addresses.ADDRESSES` or the NAT range `0x20`-`0x7F` starts a frame; anything else is a `Junk byte` error and does not consume the next byte |
| `LENGTH` | accepts `2 <= len <= 62`; otherwise a warning, a reset, and the same byte is re-fed at `SYNC` |
| `TYPE` | looks the type up in `frames.FRAMES` and takes the broadcast or extended layout from its `header`, falling back to `type >= 0x28` for an unlisted type |
| `PAYLOAD` | collects exactly `length - 1` bytes (routing, payload and CRC) with no byte resync inside the frame |

At frame end the CRC8/DVB-S2 is computed over the type byte, the routing bytes and the payload, and compared
with the CRC byte. A mismatch is an `error` annotation, still emits the payload annotations, and appends
`CRC error` to the whole-frame annotation. Unknown types are collected and discarded, then reported once with
their payload length, so they never desynchronise the parser.

`crsf/frames.py` is the single source of truth for frame types: `FrameSpec(frame_type, name, abbrev, header,
payload_sizes, handler, phase, summary, recognised_only)`. A spec with a handler is dispatched to
`Decoder.decode_<handler>`; `recognised_only` entries are framed and named, and `pd.py` annotates their
payload row as `<name> payload not decoded (N bytes)` so an unhandled type is never silent. The `header` of a
spec is what decides whether the frame carries the two routing bytes, which is how `0x34` logging keeps the
short header the specification gives it although its type is above `0x28`; `is_extended()` only falls back to
the `0x28` threshold for a type the registry does not list. The payload decoders are the channel family —
`0x16` (`rc_channels_packed`), `0x18` (`rc_channels_packed_11b`), `0x17` (`rc_channels_subset`) — the link
statistics family — `0x14` (`link_statistics`), `0x15` (`link_statistics_repeater`), `0x1C`
(`link_statistics_rx`) and `0x1D` (`link_statistics_tx`) — the core telemetry types, which share the single
`telemetry` handler — the remaining broadcast telemetry, which shares the `sensors` handler, the `0x2E` ELRS
status (`elrs_status`), the remote control system types — `0x28` (`device_ping`), `0x29` (`device_info`),
`0x2B` (`param_entry`), `0x2C` (`param_read`), `0x2D` (`param_write`) and `0x32` (`direct_command`) — and the
passthrough envelopes (`envelope`): `0x34`, `0x3A`, `0x3C`, `0x7A`, `0x7B`, `0x7C`, `0x7D`, `0x80`, `0x88`,
`0xAA` and `0xAC`.

`crsf/payloads/link_stats.py` holds the four link statistics layouts the same way: `decode(frame_type,
data)` returns `Field(offset, size, text)` entries and `(offset, texts)` warnings, where an offset of `None`
means the whole payload, and `pd.py` maps each offset back to the span of the bytes `size` covers. `Field`
and the length rules both live in `crsf/payloads/__init__.py`, because every family shares them:
`fit_payload()` pads a payload to the largest documented size, reports the largest documented size it
actually holds, and warns when the byte count is not one of them. A payload between two accepted sizes
decodes the smaller one and warns `(+1 trailing byte)`; one shorter than the smallest decodes nothing and
warns `need N payload bytes, got M`; one longer than the largest keeps its fields and reports the extra
bytes, as the specification requires. The link statistics layouts are ten bytes for `0x14`/`0x15`, five or
seven for `0x1C` and six or eight for `0x1D`. RSSI is stored as a `dBm * -1` magnitude and printed negated,
SNR is a signed byte, and the frame rate of `0x1D` counts ten frames per second per unit. The RF profile,
TX power and antenna bytes go through their spec enums; an index the TBS table does not define is labelled
`unknown (n)` in its own field and *not* warned about, because ELRS writes its own air rate index there and
a warning on every ELRS frame would be noise.

`crsf/payloads/telemetry.py` decodes the seven core telemetry types through one `decode(frame_type, data)`
entry point and one `telemetry` handler on the decoder, because each type is one layout rather than one
behaviour: `0x02` GPS, `0x07` variometer, `0x08` battery, `0x09` barometric altitude and vertical speed,
`0x1E` attitude, `0x21` flight mode and `0x23` GPS home. Position is degrees from a 1e-7 LSB with seven
decimals, groundspeed 0.1 km/h, heading 0.01 degrees, and both GPS types subtract the 1000 m altitude
offset. Attitude is degrees from a 100 urad LSB, which is the same 0.0001 rad/10000 the ExpressLRS
`crsf_sensor_attitude_s` documents. The `0x09` altitude is decimetres below a 10000 count offset when MSB
is clear and plain metres when MSB is set. Its vertical speed is a logarithmically packed byte in the three
byte frame of the specification and a linear `int16` in the four byte frame ExpressLRS sends, so the payload
length picks the encoding: the registry documents `(3, 4)`, not the `(2, 4)` the plan originally guessed.
`0x21` is a null terminated string decoded with UTF-8 replacement, labelled `(empty)` when it holds nothing
but the terminator, and warned about when it is longer than the 16 bytes the specification gives it.

`crsf/payloads/sensors.py` decodes the rest of the broadcast telemetry through the same
`decode(frame_type, data)` entry point: `0x03` GPS time, `0x06` GPS extended, `0x0A` airspeed, `0x0B`
heartbeat, `0x0C` RPM, `0x0D` temperature, `0x0E` voltages, `0x11` barometer, `0x12` magnetometer, `0x13`
accel and gyro, `0x1F` MAVLink flight controller and `0x22` ESP_NOW race messages, all behind the `sensors`
handler. The sizes the registry documents are decoded through `fit_payload()`, except the three repeated
reading frames, whose payload is a source id followed by as many readings as fit: three byte signed for RPM,
two byte signed centidegrees for temperature and two byte unsigned millivolts for voltages, with a leftover
byte warned about rather than dropped silently. The `0x11` temperature is a signed 32 bit centidegree count,
`0x12` stores three times the milligauss value so the display divides by three, `0x13` scales gyro counts by
`INT16_MAX / 2000` degrees per second and accel counts by `INT16_MAX / 16` g, `0x06` shows its dilution of
precision in units of 0.1, and the `0x06` track accuracy is decoded as a 0.1 degree LSB because the
specification's wording for it ("degrees scaled with 1e-1 degrees times 10") contradicts itself. `0x1F`
leaves its airspeed unit undefined, so that field is a raw count next to the MAVLink base mode flags and the
autopilot and vehicle type ids, and `0x22` reads each fixed width field to its own null terminator.

`0x2E` ELRS status is the one vendor extension among them: a bad packet count, a big endian good packet
count, a flag byte whose eight bits are named (`connected`, `model mismatch`, `armed`, the error and critical
warning bits) and a null terminated warning message, so the frame has no fixed length and is decoded on its
own.

`crsf/payloads/envelopes.py` covers the passthrough envelopes, where the inner protocol is deliberately left
alone: the payload is shown as hex bytes with the note `(inner protocol not decoded)`, under the envelope
name the registry gives the type. Two prefixes CRSF itself defines are read first: the big endian MSP
sequence number of `0x7A`/`0x7B`/`0x7C`, and the sub-id of `0x3A`, whose `0x10` handset timing correction
carries the packet rate in hertz and the offset in tenths of a microsecond. Every other sub-id is labelled
`reserved` and its bytes are shown raw.

`crsf/payloads/rc_channels.py` holds the channel family as pure functions over bytes or over a list of
bits, so `pd.py` only maps bits back to sample spans. `unpack_channels(bits, resolution)` returns
`(value, first_bit, last_bit)` per whole channel and leaves a trailing partial channel out;
`ticks_to_us()` is the `0x16`/`0x18` `(x - 992) * 5 / 8 + 1500`; `subset_ticks_to_us()` is the `0x17`
`x * scale + 988` with a scale of 1.0, 0.5, 0.25 or 0.125 for 10, 11, 12 and 13 bit channels; and
`channel_flags()` marks `unreachable` (0) and `below min`/`at max`/`above max` against the pulse widths of
the 11 bit rails 172 and 1811, so a channel packed at another resolution is judged on the same scale.
Because a channel is 11 bits, one channel annotation can span a byte boundary, and `pd.py` takes each
channel's span from its first and last bit. Payload bytes supply their first eight value bits only, so a
`uart` at 9 data bits decodes identically while fewer than 8 data bits is a `warning` rather than a
half-decoded channel list.

`0x17` carries a configuration byte: bits 0-4 are the starting channel, bits 5-6 select 10, 11, 12 or 13
bits per channel and bit 7 is the digital switch flag. The channel data after that byte is unpacked to the
frame size; a remainder of bits that does not fill a channel is reported as a warning, and the digital
switch data the spec appends after the channel bits is named by the flag but not decoded.

`crsf/payloads/rcs.py` holds the extended header types. The two fixed layouts, `0x29` device information
(46 bytes: a 32 byte name read to its terminator, the serial number, the hardware and firmware ids, the
parameter count and version) and `0x2C` parameter read (number and chunk), use the same
`decode(frame_type, data)` and `Field` interface as the broadcast families. The three variable ones add
their own entry points, because `pd.py` cannot map a fixed payload offset to a sample span for them:

- `decode_entry(number, body)` reads one assembled `0x2B` parameter and returns, besides its fields, the
  `ParamInfo` (data type, name, decimal point, text selection options) that the decoder keeps per parameter
  number. The body is the parent folder byte, the data type byte with its hidden bit, the null terminated
  name, and then the layout of that type: value/min/max/default/step/unit for `FLOAT` and for the deprecated
  integers at their own width, the semicolon separated options before the four indexes for a text selection,
  text and a maximum length for a string, a `0xFF` terminated children list for a folder, an info string,
  and status/timeout/info for a command. A type the table does not list shows its bytes as hex instead of
  guessing, and the hidden bit is reported in the type field without changing the type.
- `decode_write(data, info)` reads a `0x2D` value through that `ParamInfo`, falling back to the raw bytes
  when the parameter was never described or the value is shorter than its type.
- `decode_command(data, prefix)` names the command group and subcommand, reads the arguments the
  specification gives that subcommand, and reports the command CRC. A `0x32` frame carries a second CRC8 in
  its last payload byte, with polynomial `0xBA`, covering the frame type, both routing bytes, the command id
  and the command payload, so `crc8.command_crc8()` builds its table from the polynomial at import and the
  decoder reports the result on the checksum row (`Command CRC ok (0xNN)`, class 8 for a mismatch) next to
  the frame CRC. The ACK group `0xFF` is read as the command it answers, an action byte (`0x00` not
  executed, `0x01` the target took action) and an information string; the
  `READY`/`START`/`PROGRESS`/`CONFIRM`/`POLL` enum belongs to the `COMMAND` parameter type instead.

A `0x2B` parameter longer than one frame arrives split, and each chunk frame carries the parameter number
and the number of chunks still to come rather than a chunk index. `pd.py` accumulates the bodies per
parameter number in `self.param_chunks` and decodes the entry once, when that count reaches zero, so a
split parameter is annotated once and its fields run from the first byte of its first chunk to the last
byte of its last one. `self.param_info` keeps the last `ParamInfo` of each parameter number for `0x2D`.
Both dicts live across frames, so they are initialised in `_reset_state()`, which `__init__` and `reset()`
call next to `_reset_frame()`, rather than in the per-frame reset.

The routing bytes of an extended frame are kept in the frame state (`self.destination`, `self.origin`): the
`0x28` handler names its ping target from the destination byte, since a ping has no payload, and the `0x32`
handler needs both bytes for the command CRC.

Channel annotations follow the declared `field_units` (`raw`, `both` or `engineering`, default `both`) and
`channel_index_base` options (default 1, so the first channel is `Ch 1`). An unknown value falls back to the
declared default instead of raising.

Annotations were renumbered in M1; the ids are part of the user-visible contract:

| id | class | row | content |
| --- | --- | --- | --- |
| 0 | `frame` | Frame | whole frame, `0xC8 24 bytes 0x16 RC chan` |
| 1 | `address` | Frame | `To Flight controller (0xC8)` |
| 2 | `type` | Frame | `RC channels packed (0x16)` |
| 3 | `length` | Frame | `len 24 (type+payload+crc), payload 22` |
| 4 | `route` | Frame | extended header only: `dest ..., origin ...` |
| 5 | `field` | Payload | one annotation per decoded field, e.g. `Ch 1: 1499us (990)` |
| 6 | `checksum` | Checksum | `CRC ok (0x93)`, and `Command CRC ok (0xNN)` on a direct command |
| 7 | `warning` | Errors | invalid length, unknown type, truncated frame, short payload |
| 8 | `error` | Errors | junk byte, CRC mismatch |
| 9 | `direction` | Frame | `Direction: RX (uart rx channel)`, `rxtx_labels` only |

`flush()` reports a frame that is still incomplete. libsigrokdecode has no end-of-stream callback, so a real
session never calls it; `tests/harness.py` calls it when `flush=True` to model the end of a capture.

## Conventions to follow

- **Stay a libsigrokdecode PD.** Python 3 only, standard library plus `sigrokdecode`. No third-party
  dependencies, no pip installs, no compiled extensions.
- Keep `api_version = 3` and the existing `id = 'crsf'`, `inputs = ['uart']` contract; stacking on `uart` is
  how README tells users to use it.
- Extra modules live inside `crsf/` and are imported relatively (`from . import frames`); libsigrokdecode
  imports the directory as a package, and in-tree decoders do the same.
- Emit errors through class 8 and warnings through class 7, not through the payload row.
- Match the surrounding code style: 4-space indents, `self.put(ss, es, self.out_ann, ...)`. Existing lines
  exceed 79 columns in places, so match nearby lines rather than reformatting the file.
- Preserve the GPLv2+ header comments; there is no `LICENSE` file to update alongside them.

## Verifying changes

The fast loop needs no sigrok installation: `tests/fake/sigrokdecode` stands in for the C module, and
`tests/harness.py` drives `decode()` the way a parent decoder's `put()` does.

```bash
python3 -m compileall crsf tests
python3 -m pytest -q
```

Real verification needs libsigrokdecode plus a way to load the decoder. Install PulseView and/or sigrok-cli with
its Python bindings, then point the decoder search path at this checkout:

```bash
SIGROKDECODE_DIR=$PWD sigrok-cli -i elrs_crsf_400Mhz_500M_single_packet_16_chan_mode_4.sr \
  -P 'uart:rx=0:baudrate=115200,crsf'
```

The stack goes in **one** `-P` argument, comma-separated: sigrok-cli 0.7.2 treats each `-P` as a separate
stack, so `-P uart:... -P crsf` loads two unconnected decoders and `crsf` then dies with
`Decoder.decode() missing 3 required positional arguments`.

A decoder option goes in the same argument, after the decoder id:
`-P 'uart:rx=0:baudrate=115200,crsf:payload_bytes=yes'`, with `:` between options. The integration job in CI
decodes one capture with options and one set of defaults, so a mistake in the option declaration or in the
output registration (both of which libsigrokdecode reads before the first byte arrives) shows up there and not
in the pytest suite, which uses its own stand-in for the C base class.

Both captures are **115200 8N1**, not the 400000/420000 the filenames and earlier notes claimed: the shortest
run is ~3469 samples at 400 MHz, and only 115200 yields bytes whose CRC8/DVB-S2 checks out. The signal sits on
channel `0` (the session names its probes `0`..`15`, not `D0`..`D15`), `uart` defaults to that channel, and the
`.sr` metadata records neither fact. The two `.sr` files are the only real-world material, and they cover
exactly the two implemented frame types in ELRS 500 Hz / 16-channel mode 4 — the mode the README says it was
tested with.

## Current gaps

- Every type in `frames.FRAMES` is decoded except `0x0F` discontinued, `0x10` VTX telemetry or OpenTX sync
  and `0x27` reserved, which are `recognised_only`: framed, named, CRC-checked and annotated as not decoded.
  `0x10` needs the length-based disambiguation between the TBS VTX layout and the ExpressLRS OpenTX sync
  layout before it can be decoded honestly.
- The passthrough envelopes (`0x34`, `0x3A`, `0x3C`, `0x7A`-`0x7D`, `0x80`, `0x88`, `0xAA`, `0xAC`) name the
  protocol they carry and show its bytes as hex; the inner protocol is not decoded, by design.
- The arguments of a `0x32` subcommand are only read for the subcommands the specification documents; an
  undocumented one shows the bytes it has left as text and then as hex.
- A `0x2B` parameter whose chunks never complete is dropped silently when the capture ends.
- `0x17` reports the digital switch flag but does not decode the digital switch data the spec appends
  after the channel bits.
- The RF profile byte of `0x14`/`0x15` is decoded with the TBS enum only (4, 50 and 150 fps), so the
  air rate index an ELRS module writes there is reported as `unknown (n)`; the committed link statistics
  capture shows `unknown (4)`.
- The `crsf` output carries the frame, not a decoded payload: a consumer gets the type, the addresses, the
  payload bytes and the CRC result, and decodes the inner protocol itself.
- `payload_bytes` is off by default, so a session that wants the raw bytes has to ask for them.
- Truncated frames are only reported when `flush()` is called, i.e. by the test harness, not during a live
  sigrok session.
- `README.md` still describes the pre-M1 decoder, and there is no `CHANGELOG.md` for the annotation
  renumbering; M8 owns both.
