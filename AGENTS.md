# AGENTS.md

Guidance for agents working in this repository. Describes the project as it currently is, not as it should be.

## What this is

A **libsigrokdecode protocol decoder** (PulseView / sigrok-cli) for the TBS Crossfire / ExpressLRS **CRSF**
protocol. It is a stack decoder: it consumes the `uart` decoder's Python output and emits annotations.

This repo is a fork of `JamesCordell/sigrok_crsf_decoder` (last upstream commit March 2023), which itself was
unmaintained after that. `origin` is `jbauhaus/sigrok_crsf_decoder`; `main` is the only branch and holds the
upstream history unchanged.

## Layout

```
crsf/__init__.py                                        decoder entry point, imports Decoder from .pd
crsf/pd.py                                              the entire implementation (181 lines)
elrs_crsf_400Mhz_500M_single_packet_16_chan_mode_4.sr   ELRS capture: RC channels packed frame
elrs_crsf_400Mhz_500M_single_packet_link_status.sr      ELRS capture: link statistics frame
sikrok_crsf_screenshot.png                              PulseView screenshot used by README.md
README.md                                               install + usage notes
tests/                                                  pytest suite, runs without libsigrokdecode
tests/fake/sigrokdecode/                                stand-in for the `sigrokdecode` module
tests/harness.py                                        decoder driver, uart packet and frame builders
tests/sr_capture.py                                     .sr bundle reader and UART sampler
tests/test_captures.py                                  golden annotations for both captures
.github/workflows/ci.yml                                pytest matrix + sigrok-cli integration job
```

Both `.sr` files are sigrok session bundles (zip archives holding `version`, `metadata`, `logic-1-1`).
`metadata` reports sigrok 0.5.2, `samplerate=400 MHz`, `total probes=16`, `probe1` enabled, `unitsize=2`.

There is **no** build system, packaging, `CHANGELOG`, or `LICENSE` file. The
GPLv2+ boilerplate lives only in the file headers of `crsf/__init__.py` and `crsf/pd.py`.

## Decoder design

Single class `Decoder(srd.Decoder)` in `crsf/pd.py`, `api_version = 3`, `inputs = ['uart']`, no outputs other
than annotations. Metadata is declared as class attributes (`crsf/pd.py:31-47`) rather than a `metadata()` method;
libsigrokdecode still accepts this form.

`decode(ss, es, data)` (`crsf/pd.py:100`) receives `(ptype, rxtx, pdata)` from the `uart` decoder. Only
`ptype == 'DATA'` is used; all other packets (start/stop/parity bits, frames) are dropped, so the decoder never
sees byte framing. For `DATA`, `pdata` is `(value, bits)` where each entry of `bits` is `[bitvalue, ss, es]`.

A hand-rolled byte state machine runs in `self.count`:

| `count` | Meaning | Source |
| --- | --- | --- |
| `0` | expect address/sync byte; must be in `sync_bytes` | `crsf/pd.py:108-117` |
| `1` | length byte, accepted when `2 <= b <= 62`; payload length is `b - 2` | `crsf/pd.py:119-128` |
| `2` | frame type; must be a key of `packet_type` | `crsf/pd.py:130-138` |
| `3+` | payload accumulation until `self.count == self.len_byte + 2` | `crsf/pd.py:141-177` |

Two frame types are actually decoded; everything else in `packet_type` is only recognised by name:

- `0x16 CRSF_FRAMETYPE_RC_CHANNELS_PACKED` (`crsf/pd.py:141-160`) — appends the raw bit list, then reads 16
  channels of 11 bits each, little-endian, and annotates each as `Chan:<n> Value:<v>`.
- `0x14 LINK_STATISTICS` (`crsf/pd.py:161-177`) — keeps each byte's `(value, bits)` pair, then annotates the ten
  documented fields (uplink/downlink RSSI, LQ, SNR, active antenna, RF mode, TX power).

Known frame types that neither branch handles fall into the trailing `else` (`crsf/pd.py:178-180`), which prints
`Unknown packet type` and resets on the frame's *next* byte, so the rest of that frame is re-parsed as if it were
a fresh frame boundary. This is the main source of desynchronised output on captures containing e.g. `0x28`
DEVICE_PING or `0x29` DEVICE_INFO.

## Conventions to follow

- **Stay a libsigrokdecode PD.** Python 3 only, standard library plus `sigrokdecode` and the PD `common.*`
  helpers. No third-party dependencies, no pip installs, no compiled extensions.
- Keep `api_version = 3` and the existing `id = 'crsf'`, `inputs = ['uart']` contract; stacking on `uart` is how
  README tells users to use it.
- Annotations currently use only class `0` (`text-verbose`). Class `1` (`text-error`) is declared
  (`crsf/pd.py:41-44`) but never emitted, and `annotation_rows` maps both classes to the single `Normal` row.
  Prefer emitting errors through class `1` when adding validation.
- Match the surrounding code style: 4-space indents, `self.put(ss, es, self.out_ann, ...)`, a `reset()` helper per
  frame. Existing lines exceed 79 columns in several places, so match nearby lines rather than reformatting the
  file.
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

Left open in the header TODO block (`crsf/pd.py:20-24`) and the README:

- Only channel-packed and link-statistics frames are decoded; the other `packet_type` entries are name lookups
  only.
- No CRC8/DVB-S2 (poly `0xD5`) validation. The last byte of every decoded frame is annotated
  `Checksum crc8 poly 0xD5.` (`crsf/pd.py:158`, `crsf/pd.py:175`) as a label only, with no check and no
  indication of correctness.
- Link-statistics annotation assumes 8 UART data bits: it indexes `self.payload[1][7]` (`crsf/pd.py:165`), so a
  capture decoded with `data_bits` below 8 raises `IndexError`.
- Decoder state is initialised in three places — class body (`crsf/pd.py:76-80`), `__init__` (`crsf/pd.py:82-88`)
  and `reset()` (`crsf/pd.py:90-95`) — so a new state variable must be added to all three or it will be stale
  across frames.
- Unused module globals `RX`/`TX` (`crsf/pd.py:28-29`) and no `metadata()` method.
- No tests and no CI to catch any of the above; the README install instructions are a manual copy of `./crsf/`
  into the system decoder directory.
