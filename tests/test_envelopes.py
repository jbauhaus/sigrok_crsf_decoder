"""Passthrough envelopes: 0x34, 0x3A, 0x3C, 0x7A-0x7D, 0x80, 0x88, 0xAA, 0xAC.

An envelope is named, framed and CRC checked, and its payload is shown as the
bytes it carries: the inner protocol is not decoded. The two envelope prefixes
CRSF itself defines, the MSP sequence number and the 0x3A sub-id, are decoded
before the raw bytes. ``0x34`` logging is the one extended range type with a
short header, so it is built with ``extended=False`` here.
"""

import harness
from crsf import Decoder, frames
from crsf.pd import (ANN_CHECKSUM, ANN_ERROR, ANN_FIELD, ANN_FRAME, ANN_LENGTH,
                     ANN_ROUTE, ANN_TYPE, ANN_WARNING)
from crsf.payloads import envelopes

NOT_DECODED = 'inner protocol not decoded'
MICRO = '\u00b5'

ENVELOPE_TYPES = (0x34, 0x3A, 0x3C, 0x7A, 0x7B, 0x7C, 0x7D, 0x80, 0x88, 0xAA,
                  0xAC)


def hexbytes(data):
    return ' '.join('%02X' % byte for byte in bytearray(data))


def raw_text(label, data):
    return '%s (%d bytes): %s (%s)' % (label, len(data), hexbytes(data),
                                       NOT_DECODED)


def msp_payload(sequence, data=b''):
    return int(sequence).to_bytes(2, 'big') + bytes(bytearray(data))


def timing_payload(rate, offset):
    return (bytes(bytearray([0x10])) + int(rate).to_bytes(4, 'big')
            + int(offset).to_bytes(4, 'big', signed=True))


def field_texts(frame_type, payload):
    entries, _ = envelopes.decode(frame_type, payload)
    return tuple(entry.text for entry in entries)


def decode(data, flush=False):
    return harness.run(Decoder, harness.uart_packets(bytes(data)),
                       flush=flush)


def ann_texts(annotations, class_id):
    return [text for _, _, annotation_class, text in annotations
            if annotation_class == class_id]


def envelope_frame(frame_type, payload=b''):
    return harness.frame(0xEC, frame_type, payload, dest=0xC8, origin=0xEE,
                         extended=frame_type != 0x34)


def test_the_msp_sequence_is_decoded_and_the_payload_is_shown_raw():
    assert field_texts(0x7A, msp_payload(7, b'\x10\x20')) == (
        'MSP sequence: 7', raw_text('MSP payload', b'\x10\x20'))
    assert field_texts(0x7B, msp_payload(3, b'\x01\x02\x03')) == (
        'MSP sequence: 3', raw_text('MSP payload', b'\x01\x02\x03'))
    assert field_texts(0x7C, msp_payload(1)) == ('MSP sequence: 1',)


def test_an_msp_payload_shorter_than_its_sequence_is_shown_raw():
    assert field_texts(0x7A, b'\x01') == (raw_text('MSP payload', b'\x01'),)


def test_the_handset_timing_correction_decodes_its_rate_and_offset():
    assert field_texts(0x3A, timing_payload(500, 1200)) == (
        'Sub-id: 0x10 handset timing correction',
        'Rate: 500Hz', 'Offset: 120.0%s%s' % (MICRO, 's'))


def test_a_negative_handset_timing_offset_keeps_its_sign():
    assert field_texts(0x3A, timing_payload(1000, -1200))[2] == (
        'Offset: -120.0%s%s' % (MICRO, 's'))


def test_a_short_handset_timing_payload_is_shown_raw():
    payload = bytes(bytearray([0x10])) + b'\x00\x00\x01'
    assert field_texts(0x3A, payload) == (
        'Sub-id: 0x10 handset timing correction',
        raw_text('Payload', b'\x00\x00\x01'))


def test_an_unknown_remote_sub_id_is_named_reserved():
    payload = bytes(bytearray([0x11])) + b'\xAA\xBB'
    assert field_texts(0x3A, payload) == (
        'Sub-id: 0x11 reserved', raw_text('Payload', b'\xAA\xBB'))


def test_every_other_envelope_shows_its_payload_raw():
    cases = (
        (0x34, b'\x01\x02\x03', 'Log payload'),
        (0x3C, b'\x00\x01', 'Payload'),
        (0x7D, b'\x00\x81\x02', 'Payload'),
        (0x80, b'\xAA\x55', 'Payload'),
        (0x88, b'\x01\x02', 'Payload'),
        (0xAA, b'\x10\x04\x01\x02\x03\x04', 'Payload'),
        (0xAC, b'\x00' * 12, 'Payload'),
    )
    for frame_type, payload, label in cases:
        assert field_texts(frame_type, payload) == (
            raw_text(label, payload),), hex(frame_type)


def test_an_envelope_without_a_payload_annotates_no_field():
    assert field_texts(0x7D, b'') == ()
    assert field_texts(0x3A, b'') == ()


def test_a_long_msp_response_is_shown_in_full():
    payload = msp_payload(9, bytes(bytearray(range(56))))
    expected = raw_text('MSP payload', bytes(bytearray(range(56))))
    assert field_texts(0x7B, payload)[1] == expected


def test_a_logging_frame_is_framed_with_a_short_header():
    data = envelope_frame(0x34, b'\x01\x02\x03')
    decoder, annotations = decode(data)
    assert data[2] == 0x34
    assert ann_texts(annotations, ANN_ROUTE) == []
    assert ann_texts(annotations, ANN_LENGTH) == [
        'len 5 (type+payload+crc), payload 3']
    assert ann_texts(annotations, ANN_TYPE) == ['Logging (0x34)']
    assert ann_texts(annotations, ANN_FRAME) == ['0xEC 5 bytes 0x34 Logging']
    assert ann_texts(annotations, ANN_CHECKSUM) == [
        'CRC ok (0x%02X)' % harness.crc8(data[2:-1])]
    assert ann_texts(annotations, ANN_FIELD) == [
        raw_text('Log payload', b'\x01\x02\x03')]
    assert decoder.state == 0


def test_an_extended_envelope_annotates_its_routing():
    data = envelope_frame(0x88, b'\x01\x02')
    _, annotations = decode(data)
    assert ann_texts(annotations, ANN_ROUTE) == [
        'dest Flight controller (0xC8), origin CRSF transmitter module (0xEE)']
    assert ann_texts(annotations, ANN_LENGTH) == [
        'len 6 (type+routing+payload+crc), payload 2']


def test_a_valid_envelope_frame_annotates_no_warning_and_no_error():
    for frame_type in ENVELOPE_TYPES:
        data = envelope_frame(frame_type, b'\x00\x00\x00')
        _, annotations = decode(data)
        assert ann_texts(annotations, ANN_WARNING) == [], hex(frame_type)
        assert ann_texts(annotations, ANN_ERROR) == [], hex(frame_type)
        assert ann_texts(annotations, ANN_CHECKSUM), hex(frame_type)


def test_every_envelope_type_names_the_envelope_handler():
    for frame_type in ENVELOPE_TYPES:
        spec = frames.get(frame_type)
        assert not spec.recognised_only, hex(frame_type)
        assert spec.handler == 'envelope', hex(frame_type)
        assert hasattr(Decoder, 'decode_' + spec.handler)


def test_every_registered_envelope_type_is_in_the_registry():
    registered = [spec.frame_type for spec in frames.FRAMES.values()
                  if spec.handler == 'envelope']
    assert sorted(registered) == sorted(ENVELOPE_TYPES)


def test_the_timing_fields_cover_the_bytes_they_read():
    payload = timing_payload(500, 1200)
    data = envelope_frame(0x3A, payload)
    packets = [packet for packet in harness.uart_packets(data)
               if packet[2][0] == 'DATA']
    entries, _ = envelopes.decode(0x3A, payload)
    _, annotations = decode(data)
    decoded = [entry for entry in annotations if entry[2] == ANN_FIELD]
    assert len(decoded) == len(entries)
    for annotation, entry in zip(decoded, entries):
        first = packets[5 + entry.offset][2][2][1][0][1]
        last = packets[5 + entry.offset + entry.size - 1][2][2][1][-1][2]
        assert annotation[:2] == (first, last)
