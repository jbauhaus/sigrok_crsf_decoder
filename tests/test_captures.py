"""Golden tests against the two committed ELRS captures.

These lock in the behaviour on the only real-world material in the repo:
the sample count, the bytes on the wire, and the exact annotation texts of
every annotation class. The payload values themselves are the ones the
pre-M1 decoder produced; only the framing annotations and the sign of a zero
RSSI reading changed with the rewritten state machine.
"""

from pathlib import Path

import harness
import sr_capture
from crsf import Decoder
from crsf.pd import (ANN_ADDRESS, ANN_CHECKSUM, ANN_ERROR, ANN_FIELD,
                     ANN_FRAME, ANN_LENGTH, ANN_ROUTE, ANN_TYPE, ANN_WARNING)

REPO_ROOT = Path(__file__).resolve().parent.parent
RC_CAPTURE = REPO_ROOT / 'elrs_crsf_400Mhz_500M_single_packet_16_chan_mode_4.sr'
LINK_CAPTURE = REPO_ROOT / 'elrs_crsf_400Mhz_500M_single_packet_link_status.sr'

BAUDRATE = 115200
SAMPLERATE = 400000000

RC_SAMPLES = 1068239
RC_FRAME = bytes(bytearray.fromhex(
    'C8 18 16 DE F3 1E 2C C0 F7 0B F0 81 0F 7C E0 03 00 00 00 00 00 00 4C 7C E2 93'))
RC_CHANNELS = (990, 990, 176, 992, 191, 992, 992, 992, 992, 0, 0, 0, 0, 0, 1811, 1811)
RC_CHANNEL_FIELDS = (
    'Ch 1: 1499us (990)',
    'Ch 2: 1499us (990)',
    'Ch 3: 990us (176)',
    'Ch 4: 1500us (992)',
    'Ch 5: 999us (191)',
    'Ch 6: 1500us (992)',
    'Ch 7: 1500us (992)',
    'Ch 8: 1500us (992)',
    'Ch 9: 1500us (992)',
    'Ch 10: 880us (0) [unreachable]',
    'Ch 11: 880us (0) [unreachable]',
    'Ch 12: 880us (0) [unreachable]',
    'Ch 13: 880us (0) [unreachable]',
    'Ch 14: 880us (0) [unreachable]',
    'Ch 15: 2012us (1811) [at max]',
    'Ch 16: 2012us (1811) [at max]',
)

LINK_SAMPLES = 786980
LINK_FRAME = bytes(bytearray.fromhex('C8 0C 14 2E 00 64 0E 00 04 02 00 00 00 28'))
LINK_FIELDS = (
    'Uplink RSSI 1: -46dBm',
    'Uplink RSSI 2: 0dBm',
    'Uplink Link Quality: 100%',
    'Uplink SNR: 14dB',
    'Active Antenna: 1',
    'RF Profile: unknown (4)',
    'Uplink TX Power: 25mW',
    'Downlink RSSI: 0dBm',
    'Downlink Link Quality: 0%',
    'Downlink SNR: 0dB',
)

RC_GOLDEN = {
    ANN_ADDRESS: ['To Flight controller (0xC8)'],
    ANN_LENGTH: ['len 24 (type+payload+crc), payload 22'],
    ANN_TYPE: ['RC channels packed (0x16)'],
    ANN_CHECKSUM: ['CRC ok (0x93)'],
    ANN_FRAME: ['0xC8 24 bytes 0x16 RC chan'],
    ANN_FIELD: list(RC_CHANNEL_FIELDS),
    ANN_ROUTE: [],
    ANN_WARNING: [],
    ANN_ERROR: [],
}

LINK_GOLDEN = {
    ANN_ADDRESS: ['To Flight controller (0xC8)'],
    ANN_LENGTH: ['len 12 (type+payload+crc), payload 10'],
    ANN_TYPE: ['Link statistics (0x14)'],
    ANN_CHECKSUM: ['CRC ok (0x28)'],
    ANN_FRAME: ['0xC8 12 bytes 0x14 Link stats'],
    ANN_FIELD: list(LINK_FIELDS),
    ANN_ROUTE: [],
    ANN_WARNING: [],
    ANN_ERROR: [],
}


def decode(path, baudrate=BAUDRATE):
    capture = sr_capture.load(path)
    packets = sr_capture.uart_packets(capture, baudrate=baudrate)
    characters = sr_capture.sample_uart(capture, baudrate=baudrate)
    decoder, annotations = harness.run(Decoder, packets, flush=True)
    return capture, characters, decoder, annotations


def texts(annotations, class_id):
    return [text for _, _, annotation_class, text in annotations
            if annotation_class == class_id]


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
    for class_id, expected in RC_GOLDEN.items():
        assert texts(annotations, class_id) == expected


def test_link_capture_annotations():
    _, _, _, annotations = decode(LINK_CAPTURE)
    for class_id, expected in LINK_GOLDEN.items():
        assert texts(annotations, class_id) == expected


def byte_span(character):
    return character.bits[0][1], character.bits[-1][2]


def test_rc_channel_annotations_walk_the_payload_in_eleven_bit_steps():
    _, characters, _, annotations = decode(RC_CAPTURE)
    channels = [entry for entry in annotations if entry[2] == ANN_FIELD]
    assert len(channels) == 16
    for previous, current in zip(channels, channels[1:]):
        assert previous[1] < current[0]
    payload = characters[3:3 + 22]
    assert channels[0][0] == payload[0].bits[0][1]
    assert channels[-1][1] == payload[-1].bits[-1][2]


def test_annotation_spans_stay_inside_the_capture():
    for path in (RC_CAPTURE, LINK_CAPTURE):
        capture, _, _, annotations = decode(path)
        for startsample, endsample, _, text in annotations:
            assert 0 <= startsample <= endsample < len(capture), text


def test_frame_annotations_cover_the_whole_frame():
    for path, frame in ((RC_CAPTURE, RC_FRAME), (LINK_CAPTURE, LINK_FRAME)):
        _, characters, _, annotations = decode(path)
        summary = [entry for entry in annotations if entry[2] == ANN_FRAME][0]
        assert summary[:2] == (byte_span(characters[0])[0],
                               byte_span(characters[-1])[1])
        assert len(characters) == len(frame)


def test_address_and_checksum_annotations_use_their_own_byte_spans():
    for path, golden in ((RC_CAPTURE, RC_GOLDEN), (LINK_CAPTURE, LINK_GOLDEN)):
        _, characters, _, annotations = decode(path)
        address = [entry for entry in annotations if entry[2] == ANN_ADDRESS][0]
        checksum = [entry for entry in annotations if entry[2] == ANN_CHECKSUM][0]
        assert address[:2] == byte_span(characters[0])
        assert checksum[:2] == byte_span(characters[-1])
        assert checksum[3] == golden[ANN_CHECKSUM][0]


def test_payload_field_annotations_use_their_own_byte_spans():
    _, characters, _, annotations = decode(LINK_CAPTURE)
    payload = characters[3:3 + 10]
    fields = [entry for entry in annotations if entry[2] == ANN_FIELD]
    for entry, character in zip(fields, payload):
        assert entry[:2] == byte_span(character)
        assert len(entry[3]) > 0


def test_crc8_matches_the_checksum_on_the_wire():
    capture = sr_capture.load(RC_CAPTURE)
    frame = sr_capture.uart_bytes(capture, baudrate=BAUDRATE)
    assert harness.crc8(frame[2:-1]) == frame[-1] == 0x93
    capture = sr_capture.load(LINK_CAPTURE)
    frame = sr_capture.uart_bytes(capture, baudrate=BAUDRATE)
    assert harness.crc8(frame[2:-1]) == frame[-1] == 0x28


def test_frame_helper_rebuilds_both_captures():
    for path, frame in ((RC_CAPTURE, RC_FRAME), (LINK_CAPTURE, LINK_FRAME)):
        assert harness.frame(frame[0], frame[2], frame[3:-1]) == frame


def test_the_captures_are_sampled_at_115200_not_at_the_rate_in_their_names():
    capture = sr_capture.load(RC_CAPTURE)
    at_115200 = sr_capture.uart_bytes(capture, baudrate=BAUDRATE)
    assert harness.crc8(at_115200[2:-1]) == at_115200[-1]
    at_400000 = sr_capture.uart_bytes(capture, baudrate=400000)
    assert at_400000 != at_115200
    assert len(at_400000) != len(at_115200)
