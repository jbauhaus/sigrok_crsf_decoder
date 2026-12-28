"""Framing state machine tests: sync, length, type, routing, CRC and resync."""

import harness
from crsf import Decoder, frames
from crsf.pd import (ANN_ADDRESS, ANN_CHECKSUM, ANN_ERROR, ANN_FIELD,
                     ANN_FRAME, ANN_LENGTH, ANN_ROUTE, ANN_TYPE, ANN_WARNING,
                     State)

LINK_PAYLOAD = bytes(bytearray.fromhex('2E 00 64 0E 00 04 02 00 00 00'))
RC_PAYLOAD = bytes(bytearray.fromhex(
    'DE F3 1E 2C C0 F7 0B F0 81 0F 7C E0 03 00 00 00 00 00 00 4C 7C E2'))
RC_CHANNELS = (990, 990, 176, 992, 191, 992, 992, 992, 992, 0, 0, 0, 0, 0,
               1811, 1811)


def link_frame(address=0xC8):
    return harness.frame(address, 0x14, LINK_PAYLOAD)


def rc_frame(crc=None):
    return harness.frame(0xC8, 0x16, RC_PAYLOAD, crc=crc)


def decode(data, flush=False, **kwargs):
    return harness.run(Decoder, harness.uart_packets(bytes(data), **kwargs),
                       flush=flush)


def texts(annotations, class_id):
    return [text for _, _, annotation_class, text in annotations
            if annotation_class == class_id]


def data_packets(data, **kwargs):
    return [packet for packet in harness.uart_packets(bytes(data), **kwargs)
            if packet[2][0] == 'DATA']


def test_a_valid_broadcast_frame_is_annotated_field_by_field():
    decoder, annotations = decode(link_frame())
    assert texts(annotations, ANN_ADDRESS) == ['To Flight controller (0xC8)']
    assert texts(annotations, ANN_LENGTH) == [
        'len 12 (type+payload+crc), payload 10']
    assert texts(annotations, ANN_TYPE) == ['Link statistics (0x14)']
    assert texts(annotations, ANN_CHECKSUM) == ['CRC ok (0x28)']
    assert texts(annotations, ANN_FRAME) == ['0xC8 12 bytes 0x14 Link stats']
    assert texts(annotations, ANN_WARNING) == []
    assert texts(annotations, ANN_ERROR) == []
    assert decoder.state == State.SYNC


def test_the_address_annotation_covers_the_sync_byte_only():
    data = link_frame()
    _, annotations = decode(data)
    bits = data_packets(data)[0][2][2][1]
    address = [entry for entry in annotations if entry[2] == ANN_ADDRESS][0]
    assert address[:2] == (bits[0][1], bits[-1][2])


def test_the_length_annotation_counts_type_payload_and_crc():
    _, annotations = decode(link_frame())
    length = [entry for entry in annotations if entry[2] == ANN_LENGTH][0]
    assert length[3] == 'len 12 (type+payload+crc), payload 10'


def test_an_extended_frame_annotates_its_routing_bytes():
    data = harness.frame(0xC8, 0x28, b'', dest=0xEE, origin=0xEA)
    decoder, annotations = decode(data)
    assert texts(annotations, ANN_ROUTE) == [
        'dest CRSF transmitter module (0xEE), origin remote control (0xEA)']
    assert texts(annotations, ANN_LENGTH) == [
        'len 4 (type+routing+payload+crc), payload 0']
    assert texts(annotations, ANN_TYPE) == ['Device ping (0x28)']
    assert texts(annotations, ANN_CHECKSUM) == [
        'CRC ok (0x%02X)' % harness.crc8(data[2:-1])]
    assert texts(annotations, ANN_FIELD) == [
        'Ping target: CRSF transmitter module (0xEE)']
    assert decoder.state == State.SYNC


def test_the_routing_annotation_covers_destination_and_origin():
    data = harness.frame(0xC8, 0x28, b'', dest=0xEE, origin=0xEA)
    _, annotations = decode(data)
    route = [entry for entry in annotations if entry[2] == ANN_ROUTE][0]
    packets = data_packets(data)
    assert route[0] == packets[3][2][2][1][0][1]
    assert route[1] == packets[4][2][2][1][-1][2]


def test_a_device_ping_payload_is_not_read_as_routing():
    data = harness.frame(0xC8, 0x28, b'\xEE', dest=0x00, origin=0xC8)
    _, annotations = decode(data)
    assert texts(annotations, ANN_ROUTE) == [
        'dest all devices (0x00), origin Flight controller (0xC8)']
    assert texts(annotations, ANN_CHECKSUM) == [
        'CRC ok (0x%02X)' % harness.crc8(data[2:-1])]
    assert texts(annotations, ANN_FIELD) == ['Ping target: all devices (0x00)']


def test_an_invalid_length_warns_and_junks_the_reused_byte():
    data = bytes(bytearray([0xC8, 0x01])) + link_frame()
    decoder, annotations = decode(data)
    assert 'Invalid frame length 1' in texts(annotations, ANN_WARNING)
    assert texts(annotations, ANN_ERROR) == ['Junk byte 0x01']
    assert texts(annotations, ANN_CHECKSUM) == ['CRC ok (0x28)']
    assert len(texts(annotations, ANN_FIELD)) == 10
    assert decoder.state == State.SYNC


def test_an_invalid_length_byte_that_is_an_address_starts_the_next_frame():
    data = bytes(bytearray([0xC8])) + link_frame(address=0x00)
    decoder, annotations = decode(data)
    assert 'Invalid frame length 0' in texts(annotations, ANN_WARNING)
    assert texts(annotations, ANN_ADDRESS) == [
        'To Flight controller (0xC8)', 'To all devices (0x00)']
    assert texts(annotations, ANN_CHECKSUM) == ['CRC ok (0x28)']
    assert len(texts(annotations, ANN_FIELD)) == 10
    assert decoder.state == State.SYNC


def test_a_length_above_the_maximum_is_rejected():
    data = bytes(bytearray([0xC8, 0x3F])) + link_frame()
    _, annotations = decode(data)
    assert 'Invalid frame length 63' in texts(annotations, ANN_WARNING)
    assert texts(annotations, ANN_CHECKSUM) == ['CRC ok (0x28)']
    assert len(texts(annotations, ANN_FIELD)) == 10


def test_junk_bytes_between_frames_are_errors_and_do_not_shift_the_frame():
    data = bytes(bytearray([0xFF, 0x9F])) + link_frame()
    decoder, annotations = decode(data)
    assert texts(annotations, ANN_ERROR) == ['Junk byte 0xFF', 'Junk byte 0x9F']
    assert texts(annotations, ANN_ADDRESS) == ['To Flight controller (0xC8)']
    assert texts(annotations, ANN_CHECKSUM) == ['CRC ok (0x28)']
    assert len(texts(annotations, ANN_FIELD)) == 10
    assert decoder.state == State.SYNC


def test_an_unknown_type_is_consumed_without_desynchronising():
    unknown = harness.frame(0xC8, 0x1A, b'\x01\x02\x03')
    decoder, annotations = decode(unknown + link_frame())
    assert 'Type 0x1A (unknown, 3 payload bytes)' in texts(annotations, ANN_WARNING)
    assert texts(annotations, ANN_ADDRESS) == ['To Flight controller (0xC8)'] * 2
    assert texts(annotations, ANN_CHECKSUM)[-1] == 'CRC ok (0x28)'
    assert len(texts(annotations, ANN_FIELD)) == 10
    assert decoder.state == State.SYNC


def test_an_unknown_extended_type_is_counted_after_its_routing_bytes():
    unknown = harness.frame(0xC8, 0x99, b'\xAA\xBB', dest=0xEE, origin=0xEA)
    _, annotations = decode(unknown + link_frame())
    assert 'Type 0x99 (unknown, 2 payload bytes)' in texts(annotations, ANN_WARNING)
    assert texts(annotations, ANN_CHECKSUM)[-1] == 'CRC ok (0x28)'
    assert len(texts(annotations, ANN_FIELD)) == 10


def test_a_crc_error_is_flagged_but_the_payload_is_still_decoded():
    bad = harness.crc8(rc_frame()[2:-1]) ^ 0xFF
    data = rc_frame(crc=bad)
    _, annotations = decode(data)
    assert texts(annotations, ANN_CHECKSUM) == []
    assert texts(annotations, ANN_ERROR) == [
        'CRC error (expected 0x93, got 0x%02X)' % bad]
    assert texts(annotations, ANN_FRAME) == [
        '0xC8 24 bytes 0x16 RC chan, CRC error']
    channels = [int(text.split('(')[1].split(')')[0])
                for text in texts(annotations, ANN_FIELD)]
    assert channels == list(RC_CHANNELS)


def test_a_truncated_frame_is_reported_when_the_stream_ends():
    decoder, annotations = decode(link_frame()[:-4], flush=True)
    warnings = texts(annotations, ANN_WARNING)
    assert len(warnings) == 1
    assert warnings[0].startswith('Truncated frame: 0xC8 ')
    assert decoder.state == State.SYNC


def test_a_complete_frame_is_not_reported_as_truncated():
    _, annotations = decode(link_frame(), flush=True)
    assert texts(annotations, ANN_WARNING) == []


def test_flush_before_any_frame_does_nothing():
    _, annotations = decode(b'', flush=True)
    assert annotations == []


def test_the_parser_recovers_after_a_crc_error():
    bad = harness.frame(0xC8, 0x14, LINK_PAYLOAD, crc=0x00)
    _, annotations = decode(bad + link_frame())
    assert len(texts(annotations, ANN_ERROR)) == 1
    assert texts(annotations, ANN_CHECKSUM) == ['CRC ok (0x28)']
    assert len(texts(annotations, ANN_FIELD)) == 20


def test_every_annotation_span_is_ordered():
    frames_to_decode = [
        link_frame(),
        rc_frame(),
        b'\xFF' + link_frame(),
        harness.frame(0xC8, 0x28, b'', dest=0xEE, origin=0xEA),
    ]
    for data in frames_to_decode:
        _, annotations = decode(data)
        assert annotations
        for startsample, endsample, _, text in annotations:
            assert 0 <= startsample <= endsample, text


def test_a_short_rc_payload_warns_instead_of_raising():
    data = harness.frame(0xC8, 0x16, b'\x00\x01\x02')
    _, annotations = decode(data)
    assert texts(annotations, ANN_WARNING) == [
        'RC channels need 22 payload bytes, got 3']
    assert texts(annotations, ANN_FIELD) == []


def test_an_empty_rc_payload_warns_instead_of_raising():
    data = harness.frame(0xC8, 0x16, b'')
    _, annotations = decode(data)
    assert texts(annotations, ANN_WARNING) == [
        'RC channels need 22 payload bytes, got 0']
    assert texts(annotations, ANN_FIELD) == []


def test_short_link_statistics_warns_instead_of_raising():
    data = harness.frame(0xC8, 0x14, b'\x2E\x00\x64')
    _, annotations = decode(data)
    assert texts(annotations, ANN_WARNING) == [
        'Link statistics need 10 payload bytes, got 3']
    assert texts(annotations, ANN_FIELD) == []


def test_garbage_produces_only_warnings_and_errors():
    garbage = bytes(bytearray([0xFF, 0x9E, 0xFD, 0x01, 0xFE, 0x9D]))
    _, annotations = decode(garbage * 8, flush=True)
    assert annotations
    assert set(entry[2] for entry in annotations) <= {ANN_WARNING, ANN_ERROR}


def test_a_recognised_but_undecoded_type_says_its_payload_is_not_decoded():
    data = harness.frame(0xC8, 0x10, b'\xEC\x0E\x5B\x8E\x01')
    _, annotations = decode(data)
    assert texts(annotations, ANN_TYPE) == [
        'VTX telemetry or OpenTX sync (0x10)']
    assert texts(annotations, ANN_FIELD) == [
        'VTX telemetry or OpenTX sync payload not decoded (5 bytes)']
    assert texts(annotations, ANN_WARNING) == []


def test_a_reserved_type_keeps_its_payload_undecoded():
    data = harness.frame(0xC8, 0x27, b'\x01\x02')
    _, annotations = decode(data)
    assert texts(annotations, ANN_FIELD) == [
        'Reserved payload not decoded (2 bytes)']


def test_a_discontinued_type_without_a_payload_is_still_labelled():
    data = harness.frame(0xC8, 0x0F)
    _, annotations = decode(data)
    assert texts(annotations, ANN_TYPE) == ['Discontinued (0x0F)']
    assert texts(annotations, ANN_FIELD) == [
        'Discontinued payload not decoded (0 bytes)']


def test_every_decoded_type_names_an_implemented_handler():
    decoded = [spec for spec in frames.FRAMES.values()
               if not spec.recognised_only]
    assert decoded
    for spec in decoded:
        assert spec.handler
        assert hasattr(Decoder, 'decode_' + spec.handler)


def test_the_two_capture_frame_types_are_decoded():
    assert frames.get(0x16).handler == 'rc_channels_packed'
    assert frames.get(0x14).handler == 'link_statistics'
    assert not frames.is_extended(0x14)
    assert not frames.is_extended(0x27)
    assert frames.is_extended(0x28)
    assert not frames.is_extended(0x34)
    assert frames.is_extended(0x3A)
