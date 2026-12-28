"""Arbitrary byte streams: no exceptions, no impossible spans, no desync.

Every other test feeds the decoder a frame somebody meant to send. This one
feeds it noise, a frame hidden behind noise, a frame cut short and the longest
frame the protocol allows, because a capture that contains any of those must
still decode the frames around them.
"""

import random

import harness
from crsf import Decoder, addresses
from crsf.pd import (ANN_CHECKSUM, ANN_ERROR, ANN_FIELD, ANN_FRAME,
                     ANN_LENGTH, ANN_TYPE, ANN_WARNING, State)

LINK_PAYLOAD = bytes(bytearray.fromhex('2E 00 64 0E 00 04 02 00 00 00'))
LINK_FRAME = harness.frame(0xC8, 0x14, LINK_PAYLOAD)

STREAM_COUNT = 5000
GARBAGE_BYTES = tuple(value for value in range(0x01, 0x100)
                      if not addresses.is_address(value))


def decode(data, options=None, flush=True):
    return harness.run(Decoder, harness.uart_packets(bytes(data)),
                       options=options, flush=flush)


def texts(annotations, class_id):
    return [text for _, _, annotation_class, text in annotations
            if annotation_class == class_id]


def test_five_thousand_random_streams_decode_without_raising():
    for seed in range(STREAM_COUNT):
        generator = random.Random(seed)
        length = generator.randint(1, 64)
        data = bytes(bytearray(generator.getrandbits(8)
                               for _ in range(length)))
        decoder, annotations = decode(data)
        assert decoder.state in range(4)
        for startsample, endsample, _, text in annotations:
            assert 0 <= startsample <= endsample, (seed, text)
        for startsample, endsample, _, data_put in decoder.puts:
            assert startsample <= endsample, (seed, data_put)


def test_random_streams_only_ever_error_on_what_they_could_not_parse():
    for seed in range(0, STREAM_COUNT, 100):
        generator = random.Random(seed)
        data = bytes(bytearray(generator.getrandbits(8)
                               for _ in range(generator.randint(1, 64))))
        _, annotations = decode(data)
        for text in texts(annotations, ANN_ERROR):
            assert text.startswith(('Junk byte', 'CRC error')), text


def test_a_frame_behind_up_to_eight_junk_bytes_is_still_decoded():
    for count in range(9):
        for seed in range(8):
            generator = random.Random(seed)
            garbage = bytes(bytearray(generator.choice(GARBAGE_BYTES)
                                      for _ in range(count)))
            decoder, annotations = decode(garbage + LINK_FRAME)
            assert texts(annotations, ANN_CHECKSUM) == ['CRC ok (0x28)'], (
                count, seed)
            assert texts(annotations, ANN_FRAME) == [
                '0xC8 12 bytes 0x14 Link stats'], (count, seed)
            assert texts(annotations, ANN_TYPE) == [
                'Link statistics (0x14)'], (count, seed)
            assert decoder.state == State.SYNC


def test_a_frame_behind_a_false_start_is_still_decoded():
    for garbage in (b'\xC8', b'\xC8\x00', b'\xC8\xFF\xEC', b'\x00\x00\x00',
                    b'\xEC\x01', b'\x00\xFF'):
        decoder, annotations = decode(garbage + LINK_FRAME)
        assert texts(annotations, ANN_CHECKSUM) == ['CRC ok (0x28)'], garbage
        assert texts(annotations, ANN_FRAME) == [
            '0xC8 12 bytes 0x14 Link stats'], garbage


def test_two_frames_with_junk_between_them_are_both_decoded():
    data = LINK_FRAME + bytes(bytearray.fromhex('01 02 03')) + LINK_FRAME
    _, annotations = decode(data)
    assert texts(annotations, ANN_CHECKSUM) == ['CRC ok (0x28)',
                                                'CRC ok (0x28)']


def test_garbage_alone_produces_only_errors_and_no_frame_annotation():
    data = bytes(bytearray(GARBAGE_BYTES[:32]))
    decoder, annotations = decode(data)
    assert texts(annotations, ANN_FRAME) == []
    assert texts(annotations, ANN_CHECKSUM) == []
    assert texts(annotations, ANN_WARNING) == []
    assert len(texts(annotations, ANN_ERROR)) == len(data)
    assert decoder.state == State.SYNC


def test_a_truncated_frame_is_reported_when_the_stream_ends():
    data = LINK_FRAME[:-3]
    _, annotations = decode(data)
    assert texts(annotations, ANN_CHECKSUM) == []
    assert texts(annotations, ANN_WARNING) == [
        'Truncated frame: 0xC8 9 of 12 bytes received']


def test_a_truncated_routing_header_is_reported_when_the_stream_ends():
    data = harness.frame(0xEE, 0x32, bytes(bytearray.fromhex('0C 3D' * 4)),
                         dest=0xC8, origin=0xEE)[:3]
    _, annotations = decode(data)
    assert texts(annotations, ANN_CHECKSUM) == []
    assert texts(annotations, ANN_WARNING) == [
        'Truncated frame: 0xEE 1 of 12 bytes received']


def test_the_longest_frame_the_protocol_allows_decodes():
    payload = bytes(bytearray(range(58)))
    data = harness.frame(0xC8, 0xAA, payload, dest=0xC8, origin=0xEE)
    assert data[1] == 62
    decoder, annotations = decode(data)
    assert texts(annotations, ANN_LENGTH) == [
        'len 62 (type+routing+payload+crc), payload 58']
    assert texts(annotations, ANN_CHECKSUM) == [
        'CRC ok (0x%02X)' % harness.crc8(data[2:-1])]
    assert texts(annotations, ANN_ERROR) == []
    assert texts(annotations, ANN_WARNING) == []
    assert decoder.state == State.SYNC


def test_a_length_above_the_protocol_maximum_is_a_warning_not_a_frame():
    for length in (0, 1, 63, 64, 255):
        data = bytes(bytearray([0xC8, length])) + LINK_FRAME[2:]
        decoder, annotations = decode(data)
        assert texts(annotations, ANN_WARNING)[0] == (
            'Invalid frame length %d' % length), length
        assert decoder.state in range(4)


def test_an_invalid_length_does_not_lose_the_frame_that_starts_on_its_byte():
    data = bytes(bytearray([0xC8, 0xFF])) + LINK_FRAME
    _, annotations = decode(data)
    assert texts(annotations, ANN_WARNING) == ['Invalid frame length 255']
    assert texts(annotations, ANN_ERROR) == ['Junk byte 0xFF']
    assert texts(annotations, ANN_CHECKSUM) == ['CRC ok (0x28)']
    assert len(texts(annotations, ANN_FIELD)) == 10


def test_a_stream_that_ends_after_a_complete_frame_reports_nothing_extra():
    decoder, annotations = decode(LINK_FRAME)
    assert texts(annotations, ANN_WARNING) == []
    assert texts(annotations, ANN_CHECKSUM) == ['CRC ok (0x28)']
    assert decoder.state == State.SYNC
