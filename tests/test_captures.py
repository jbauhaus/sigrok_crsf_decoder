"""Golden tests against the two committed ELRS captures.

These lock in the behaviour that works today, before the framing and payload
handlers get rewritten. Everything here is stated as literal capture facts:
the sample count, the bytes on the wire, and the exact annotation texts.
"""

from pathlib import Path

import harness
import sr_capture
from crsf import Decoder

REPO_ROOT = Path(__file__).resolve().parent.parent
RC_CAPTURE = REPO_ROOT / 'elrs_crsf_400Mhz_500M_single_packet_16_chan_mode_4.sr'
LINK_CAPTURE = REPO_ROOT / 'elrs_crsf_400Mhz_500M_single_packet_link_status.sr'

BAUDRATE = 115200
SAMPLERATE = 400000000

RC_SAMPLES = 1068239
RC_FRAME = bytes(bytearray.fromhex(
    'C8 18 16 DE F3 1E 2C C0 F7 0B F0 81 0F 7C E0 03 00 00 00 00 00 00 4C 7C E2 93'))
RC_CHANNELS = (990, 990, 176, 992, 191, 992, 992, 992, 992, 0, 0, 0, 0, 0, 1811, 1811)

LINK_SAMPLES = 786980
LINK_FRAME = bytes(bytearray.fromhex('C8 0C 14 2E 00 64 0E 00 04 02 00 00 00 28'))

SYNC_TEXT = 'To Flight Controller'
LENGTH_PREFIX = 'Num of bytes succeeding:'
CRC_LABEL = 'Checksum crc8 poly 0xD5.'

RC_ANNOTATIONS = (
    (0, SYNC_TEXT),
    (0, LENGTH_PREFIX + '22'),
    (0, 'CRSF_FRAMETYPE_RC_CHANNELS_PACKED'),
    (0, 'Chan:0 Value:990'),
    (0, 'Chan:1 Value:990'),
    (0, 'Chan:2 Value:176'),
    (0, 'Chan:3 Value:992'),
    (0, 'Chan:4 Value:191'),
    (0, 'Chan:5 Value:992'),
    (0, 'Chan:6 Value:992'),
    (0, 'Chan:7 Value:992'),
    (0, 'Chan:8 Value:992'),
    (0, 'Chan:9 Value:0'),
    (0, 'Chan:10 Value:0'),
    (0, 'Chan:11 Value:0'),
    (0, 'Chan:12 Value:0'),
    (0, 'Chan:13 Value:0'),
    (0, 'Chan:14 Value:1811'),
    (0, 'Chan:15 Value:1811'),
    (0, CRC_LABEL),
)

LINK_ANNOTATIONS = (
    (0, SYNC_TEXT),
    (0, LENGTH_PREFIX + '10'),
    (0, 'LINK_STATISTICS'),
    (0, 'Uplink RSSI 1: -46dB'),
    (0, 'Uplink RSSI 2: -0dB'),
    (0, 'Uplink Link Quality: 100'),
    (0, 'Uplink SNR: 14dB'),
    (0, 'Active Antenna: 0'),
    (0, 'RF Mode: 4'),
    (0, 'Uplink TX Power: 2 mW'),
    (0, 'Downlink RSSI: -0dB'),
    (0, 'Downlink Link Quality: 0'),
    (0, 'Downlink SNR: 0dB'),
    (0, CRC_LABEL),
)


def decode(path, baudrate=BAUDRATE):
    capture = sr_capture.load(path)
    packets = sr_capture.uart_packets(capture, baudrate=baudrate)
    characters = sr_capture.sample_uart(capture, baudrate=baudrate)
    decoder, annotations = harness.run(Decoder, packets)
    return capture, characters, decoder, annotations


def texts(annotations):
    return tuple((class_id, text) for _, _, class_id, text in annotations)


def test_rc_capture_metadata():
    capture = sr_capture.load(RC_CAPTURE)
    assert capture.samplerate == SAMPLERATE
    assert capture.unitsize == 2
    assert capture.probe_count == 16
    assert len(capture) == RC_SAMPLES
    assert len(capture.probe_bits(0)) == RC_SAMPLES


def test_link_capture_metadata():
    capture = sr_capture.load(LINK_CAPTURE)
    assert capture.samplerate == SAMPLERATE
    assert capture.unitsize == 2
    assert capture.probe_count == 16
    assert len(capture) == LINK_SAMPLES


def test_rc_capture_bytes():
    capture = sr_capture.load(RC_CAPTURE)
    assert sr_capture.uart_bytes(capture, baudrate=BAUDRATE) == RC_FRAME


def test_link_capture_bytes():
    capture = sr_capture.load(LINK_CAPTURE)
    assert sr_capture.uart_bytes(capture, baudrate=BAUDRATE) == LINK_FRAME


def test_rc_capture_annotations():
    _, _, _, annotations = decode(RC_CAPTURE)
    assert texts(annotations) == RC_ANNOTATIONS


def test_link_capture_annotations():
    _, _, _, annotations = decode(LINK_CAPTURE)
    assert texts(annotations) == LINK_ANNOTATIONS


def byte_span(character):
    return character.bits[0][1], character.bits[-1][2]


def test_rc_channel_annotations_walk_the_payload_in_eleven_bit_steps():
    _, characters, _, annotations = decode(RC_CAPTURE)
    channels = annotations[3:3 + 16]
    assert [text.split()[0] for _, _, _, text in channels] == [
        'Chan:%d' % index for index in range(16)]
    for previous, current in zip(channels, channels[1:]):
        assert previous[1] < current[0]
    payload = characters[3:3 + 22]
    assert channels[0][0] == payload[0].bits[0][1]
    assert channels[-1][1] == payload[-1].bits[-1][2]


def test_annotation_spans_stay_inside_the_capture_and_in_order():
    for path in (RC_CAPTURE, LINK_CAPTURE):
        capture, _, _, annotations = decode(path)
        previous = 0
        for startsample, endsample, _, text in annotations:
            assert 0 <= startsample <= endsample < len(capture), text
            assert startsample >= previous, text
            previous = startsample


def test_checksum_and_sync_annotations_use_their_own_byte_spans():
    for path in (RC_CAPTURE, LINK_CAPTURE):
        _, characters, _, annotations = decode(path)
        assert annotations[0][:2] == byte_span(characters[0])
        assert annotations[-1][:2] == byte_span(characters[-1])
        assert annotations[-1][3] == CRC_LABEL


def test_crc8_matches_the_checksum_on_the_wire():
    capture = sr_capture.load(RC_CAPTURE)
    frame = sr_capture.uart_bytes(capture, baudrate=BAUDRATE)
    assert harness.crc8(frame[2:-1]) == frame[-1] == 0x93
    capture = sr_capture.load(LINK_CAPTURE)
    frame = sr_capture.uart_bytes(capture, baudrate=BAUDRATE)
    assert harness.crc8(frame[2:-1]) == frame[-1] == 0x28


def test_frame_helper_rebuilds_both_captures():
    capture = sr_capture.load(RC_CAPTURE)
    frame = sr_capture.uart_bytes(capture, baudrate=BAUDRATE)
    assert harness.frame(frame[0], frame[2], frame[3:-1]) == frame
    capture = sr_capture.load(LINK_CAPTURE)
    frame = sr_capture.uart_bytes(capture, baudrate=BAUDRATE)
    assert harness.frame(frame[0], frame[2], frame[3:-1]) == frame


def test_the_captures_are_sampled_at_115200_not_at_the_rate_in_their_names():
    capture = sr_capture.load(RC_CAPTURE)
    at_115200 = sr_capture.uart_bytes(capture, baudrate=BAUDRATE)
    assert harness.crc8(at_115200[2:-1]) == at_115200[-1]
    at_400000 = sr_capture.uart_bytes(capture, baudrate=400000)
    assert at_400000 != at_115200
    assert len(at_400000) != len(at_115200)
