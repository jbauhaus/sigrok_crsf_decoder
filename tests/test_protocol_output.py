"""The ``crsf`` python output, and what a decoder stacked on it receives.

The record is one ``frames.Frame`` per complete frame, put on the sample span
of the whole frame, in sample order, so a decoder written on top of this one
never has to parse the byte stream again.
"""

import sigrokdecode as srd

import harness
from crsf import Decoder, frames
from crsf.pd import ANN_FRAME

LINK_PAYLOAD = bytes(bytearray.fromhex('2E 00 64 0E 00 04 02 00 00 00'))
RC_PAYLOAD = bytes(bytearray.fromhex(
    'DE F3 1E 2C C0 F7 0B F0 81 0F 7C E0 03 00 00 00 00 00 00 4C 7C E2'))

LINK_FRAME = harness.frame(0xC8, 0x14, LINK_PAYLOAD)
RC_FRAME = harness.frame(0xEC, 0x16, RC_PAYLOAD)
PING_FRAME = harness.frame(0xC8, 0x28, b'', dest=0xEE, origin=0xEA)


def decode(data, options=None, flush=False):
    return harness.run(Decoder, harness.uart_packets(bytes(data)),
                       options=options, flush=flush)


def test_the_decoder_declares_a_crsf_output():
    assert Decoder.outputs == ['crsf']


def test_the_output_is_registered_next_to_the_annotations():
    decoder, _ = decode(LINK_FRAME)
    assert decoder.out_ann == 0
    assert decoder.out_proto == 1
    assert decoder.registered_outputs == [(srd.OUTPUT_ANN, None),
                                          (srd.OUTPUT_PYTHON, None)]


def test_a_broadcast_frame_becomes_one_record():
    decoder, _ = decode(LINK_FRAME)
    records = harness.records(decoder)
    assert len(records) == 1
    record = records[0][2]
    assert record.type == 0x14
    assert record.address == 0xC8
    assert record.destination is None
    assert record.origin is None
    assert record.payload == LINK_PAYLOAD
    assert record.crc_ok is True


def test_an_extended_frame_record_keeps_both_routing_bytes():
    decoder, _ = decode(PING_FRAME)
    record = harness.records(decoder)[0][2]
    assert record.type == 0x28
    assert record.address == 0xC8
    assert record.destination == 0xEE
    assert record.origin == 0xEA
    assert record.payload == b''
    assert record.crc_ok is True


def test_the_record_covers_the_whole_frame_in_sample_numbers():
    decoder, annotations = decode(RC_FRAME)
    record = harness.records(decoder)[0]
    frame = [entry for entry in annotations if entry[2] == ANN_FRAME][0]
    assert record[:2] == frame[:2]


def test_frames_arrive_one_record_each_in_sample_order():
    decoder, _ = decode(LINK_FRAME + RC_FRAME + PING_FRAME)
    records = harness.records(decoder)
    assert [record[2].type for record in records] == [0x14, 0x16, 0x28]
    starts = [record[0] for record in records]
    assert starts == sorted(starts)
    assert [record[2].payload for record in records] == [
        LINK_PAYLOAD, RC_PAYLOAD, b'']


def test_a_corrupt_frame_is_reported_as_such_in_its_record():
    data = bytearray(LINK_FRAME)
    data[-1] ^= 0xFF
    decoder, _ = decode(data)
    record = harness.records(decoder)[0][2]
    assert record.crc_ok is False
    assert record.payload == LINK_PAYLOAD


def test_an_unvalidated_crc_is_neither_true_nor_false():
    decoder, _ = decode(LINK_FRAME, options={'validate_crc': 'no'})
    record = harness.records(decoder)[0][2]
    assert record.crc_ok is None


def test_an_unknown_frame_type_still_produces_a_record():
    payload = bytes(bytearray.fromhex('01 02 03'))
    data = harness.frame(0xC8, 0x3E, payload, dest=0xEE, origin=0xC8)
    decoder, _ = decode(data)
    record = harness.records(decoder)[0][2]
    assert record.type == 0x3E
    assert frames.get(0x3E) is None
    assert record.payload == payload
    assert record.crc_ok is True


def test_junk_and_a_truncated_frame_produce_no_record():
    decoder, _ = decode(bytes(bytearray.fromhex('01 02 03')) + LINK_FRAME[:5],
                        flush=True)
    assert [record[2].type for record in harness.records(decoder)] == []
