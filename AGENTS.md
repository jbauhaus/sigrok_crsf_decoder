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
elrs_crsf_400Mhz_500M_single_packet_16_chan_mode_4.sr   ELRS capture: RC channels packed frame
elrs_crsf_400Mhz_500M_single_packet_link_status.sr      ELRS capture: link statistics frame
sikrok_crsf_screenshot.png                              PulseView screenshot used by README.md
README.md                                               install + usage notes
plan.md                                                 milestone plan, M0 and M1 done
tests/                                                  pytest suite, runs without libsigrokdecode
tests/fake/sigrokdecode/                                stand-in for the `sigrokdecode` module
tests/harness.py                                        decoder driver, uart packet and frame builders
tests/sr_capture.py                                     .sr bundle reader and UART sampler
tests/test_captures.py                                  golden annotations for both captures
tests/test_crc8.py                                      CRC8 table, reference and bit-flip tests
tests/test_fields.py                                    reader and formatter tests
tests/test_framing.py                                   sync/length/type/routing/CRC/resync tests
tests/test_spans.py                                     annotation spans for data_bits 5-9
.github/workflows/ci.yml                                pytest matrix + sigrok-cli integration job
```

Both `.sr` files are sigrok session bundles (zip archives holding `version`, `metadata`, `logic-1-1`).
`metadata` reports sigrok 0.5.2, `samplerate=400 MHz`, `total probes=16`, `probe1` enabled, `unitsize=2`.

There is **no** build system, packaging, `CHANGELOG`, or `LICENSE` file. The
GPLv2+ boilerplate lives only in the file headers of `crsf/*.py`.

## Decoder design

Single class `Decoder(srd.Decoder)` in `crsf/pd.py`, `api_version = 3`, `inputs = ['uart']`, no outputs other
than annotations. Metadata is declared as class attributes rather than a `metadata()` method; libsigrokdecode
still accepts this form.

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
| `TYPE` | looks the type up in `frames.FRAMES` and decides broadcast (`< 0x28`) or extended (`>= 0x28`) layout |
| `PAYLOAD` | collects exactly `length - 1` bytes (routing, payload and CRC) with no byte resync inside the frame |

At frame end the CRC8/DVB-S2 is computed over the type byte, the routing bytes and the payload, and compared
with the CRC byte. A mismatch is an `error` annotation, still emits the payload annotations, and appends
`CRC error` to the whole-frame annotation. Unknown types are collected and discarded, then reported once with
their payload length, so they never desynchronise the parser.

`crsf/frames.py` is the single source of truth for frame types: `FrameSpec(frame_type, name, abbrev, header,
payload_sizes, handler, phase, summary, recognised_only)`. A spec with a handler is dispatched to
`Decoder.decode_<handler>`; `recognised_only` entries are framed and named but not decoded. Two payload
decoders exist today, `0x16` (`rc_channels_packed`) and `0x14` (`link_statistics`).

Annotations were renumbered in M1; the ids are part of the user-visible contract:

| id | class | row | content |
| --- | --- | --- | --- |
| 0 | `frame` | Frame | whole frame, `0xC8 24 bytes 0x16 RC chan` |
| 1 | `address` | Frame | `To Flight controller (0xC8)` |
| 2 | `type` | Frame | `RC channels packed (0x16)` |
| 3 | `length` | Frame | `len 24 (type+payload+crc), payload 22` |
| 4 | `route` | Frame | extended header only: `dest ..., origin ...` |
| 5 | `field` | Payload | one annotation per decoded field |
| 6 | `checksum` | Checksum | `CRC ok (0x93)` |
| 7 | `warning` | Errors | invalid length, unknown type, truncated frame, short payload |
| 8 | `error` | Errors | junk byte, CRC mismatch |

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

Both captures are **115200 8N1**, not the 400000/420000 the filenames and earlier notes claimed: the shortest
run is ~3469 samples at 400 MHz, and only 115200 yields bytes whose CRC8/DVB-S2 checks out. The signal sits on
channel `0` (the session names its probes `0`..`15`, not `D0`..`D15`), `uart` defaults to that channel, and the
`.sr` metadata records neither fact. The two `.sr` files are the only real-world material, and they cover
exactly the two implemented frame types in ELRS 500 Hz / 16-channel mode 4 — the mode the README says it was
tested with.

## Current gaps

- Only channel-packed and link-statistics payloads are decoded. Every other type in `frames.FRAMES` is
  `recognised_only`: it is framed, named and CRC-checked, but its payload is not decoded.
- `0x14` link statistics still prints RSSI as a positive magnitude with a `dB` unit rather than signed `dBm`,
  and RF mode and TX power are raw indexes; M3 owns that.
- There are no decoder options and no `outputs`; annotation texts are the only interface.
- Truncated frames are only reported when `flush()` is called, i.e. by the test harness, not during a live
  sigrok session.
- `README.md` still describes the pre-M1 decoder, and there is no `CHANGELOG.md` for the annotation
  renumbering; M8 owns both.
