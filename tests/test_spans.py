"""Annotation sample spans, independent of the UART data width.

Every span must come from the bit spans the ``uart`` decoder supplies, never
from a fixed bit index, so a capture decoded with 5 to 9 data bits works.
"""

import harness
from crsf import Decoder
from crsf.pd import ANN_ADDRESS, ANN_CHECKSUM, ANN_FIELD, State

LINK_PAYLOAD = bytes(bytearray.fromhex('2E 00 64 0E 00 04 02 00 00 00'))
RC_PAYLOAD = bytes(bytearray.fromhex(
    'DE F3 1E 2C C0 F7 0B F0 81 0F 7C E0 03 00 00 00 00 00 00 4C 7C E2'))


def broadcast_link_frame():
    return harness.frame(0x00, 0x14, LINK_PAYLOAD)


def decode(data, data_bits=8, flush=False):
    packets = harness.uart_packets(bytes(data), data_bits=data_bits)
    return harness.run(Decoder, packets, flush=flush)


def texts(annotations, class_id):
    return [text for _, _, annotation_class, text in annotations
            if annotation_class == class_id]


def test_a_seven_bit_stream_still_decodes_a_broadcast_frame():
    frame = broadcast_link_frame()
    decoder, annotations = decode(frame, data_bits=7)
    assert texts(annotations, ANN_CHECKSUM) == [
        'CRC ok (0x%02X)' % harness.crc8(frame[2:-1])]
    assert len(texts(annotations, ANN_FIELD)) == 10
    assert decoder.state == State.SYNC


def test_link_statistics_does_not_index_past_the_data_bits():
    frame = broadcast_link_frame()
    for data_bits in (5, 6, 7, 8, 9):
        _, annotations = decode(frame, data_bits=data_bits)
        for startsample, endsample, _, text in annotations:
            assert 0 <= startsample <= endsample, text


def test_byte_spans_follow_the_uart_bits_for_every_data_width():
    frame = broadcast_link_frame()
    for data_bits in (5, 6, 7, 8, 9):
        packets = harness.uart_packets(frame, data_bits=data_bits)
        data_packets = [packet for packet in packets if packet[2][0] == 'DATA']
        decoder = Decoder()
        decoder.start()
        for startsample, endsample, data in packets:
            decoder.decode(startsample, endsample, data)
        address = [entry for entry in harness.annotations(decoder)
                   if entry[2] == ANN_ADDRESS][0]
        bits = data_packets[0][2][2][1]
        assert address[:2] == (bits[0][1], bits[-1][2])


def test_a_nine_bit_stream_reports_the_whole_byte_span():
    frame = harness.frame(0xC8, 0x14, LINK_PAYLOAD)
    packets = [packet for packet in harness.uart_packets(frame, data_bits=9)
               if packet[2][0] == 'DATA']
    _, annotations = decode(frame, data_bits=9)
    address = [entry for entry in annotations if entry[2] == ANN_ADDRESS][0]
    bits = packets[0][2][2][1]
    assert len(bits) == 9
    assert address[:2] == (bits[0][1], bits[-1][2])


def test_channel_spans_walk_the_payload_in_eleven_bit_steps():
    frame = harness.frame(0xC8, 0x16, RC_PAYLOAD)
    _, annotations = decode(frame)
    channels = [entry for entry in annotations if entry[2] == ANN_FIELD]
    assert len(channels) == 16
    for previous, current in zip(channels, channels[1:]):
        assert previous[1] < current[0]
    packets = [packet for packet in harness.uart_packets(frame)
               if packet[2][0] == 'DATA']
    payload = packets[3:3 + 22]
    assert channels[0][0] == payload[0][2][2][1][0][1]
    assert channels[-1][1] == payload[-1][2][2][1][-1][2]


def test_every_annotation_stays_inside_the_byte_stream():
    for frame in (broadcast_link_frame(), harness.frame(0xC8, 0x16, RC_PAYLOAD)):
        packets = harness.uart_packets(frame)
        first = packets[0][0]
        last = packets[-1][1]
        _, annotations = decode(frame)
        for startsample, endsample, _, text in annotations:
            assert first <= startsample <= endsample <= last, text


def test_an_empty_uart_stream_produces_no_annotations():
    decoder, annotations = harness.run(Decoder, [])
    assert annotations == []
    assert decoder.state == State.SYNC


def test_non_data_uart_packets_are_ignored():
    decoder = Decoder()
    decoder.start()
    for ptype in ('STARTBIT', 'STOPBIT', 'PARITYBIT', 'FRAME'):
        decoder.decode(0, 1, [ptype, 0, []])
    assert harness.annotations(decoder) == []
    assert decoder.state == State.SYNC
