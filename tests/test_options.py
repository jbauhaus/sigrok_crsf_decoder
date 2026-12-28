"""The decoder options and what each one does to the annotations.

libsigrokdecode turns the ``options`` tuple a decoder declares into a dict of
selected values, defaults filled in, and installs it on the instance before the
decoder runs. ``harness.run(options=...)`` builds the same dict, so these tests
walk the path a PulseView or sigrok-cli session takes rather than a private one.
"""

import harness
from crsf import Decoder
from crsf.pd import (ANN_CHECKSUM, ANN_DIRECTION, ANN_ERROR, ANN_FIELD,
                     ANN_FRAME)
from crsf.payloads import rc_channels
from crsf.pd import (PAYLOAD_BYTES_DEFAULT, RXTX_LABELS_DEFAULT,
                     VALIDATE_CRC_DEFAULT)

LINK_PAYLOAD = bytes(bytearray.fromhex('2E 00 64 0E 00 04 02 00 00 00'))
RC_PAYLOAD = bytes(bytearray.fromhex(
    'DE F3 1E 2C C0 F7 0B F0 81 0F 7C E0 03 00 00 00 00 00 00 4C 7C E2'))


def decode(data, options=None, rxtx=0):
    packets = harness.uart_packets(bytes(data), rxtx=rxtx)
    return harness.run(Decoder, packets, options=options)


def declared():
    """Return the option declarations, keyed by id."""
    return {spec['id']: spec for spec in Decoder.options}


def texts(annotations, class_id):
    return [text for _, _, annotation_class, text in annotations
            if annotation_class == class_id]


def link_frame(crc=None):
    return harness.frame(0xC8, 0x14, LINK_PAYLOAD, crc=crc)


def rc_frame():
    return harness.frame(0xC8, 0x16, RC_PAYLOAD)


def test_every_option_declares_its_description_default_and_choices():
    expected = {
        'validate_crc': VALIDATE_CRC_DEFAULT,
        'field_units': rc_channels.UNITS_BOTH,
        'channel_index_base': 1,
        'payload_bytes': PAYLOAD_BYTES_DEFAULT,
        'rxtx_labels': RXTX_LABELS_DEFAULT,
    }
    specs = declared()
    assert set(specs) == set(expected)
    for name, default in expected.items():
        spec = specs[name]
        assert set(spec) == {'id', 'desc', 'default', 'values'}
        assert spec['desc']
        assert spec['default'] == default
        assert spec['default'] in spec['values']


def test_the_decoder_uses_the_declared_defaults_when_there_are_no_options():
    decoder, annotations = decode(link_frame())
    assert decoder.options == {
        'validate_crc': VALIDATE_CRC_DEFAULT,
        'field_units': rc_channels.UNITS_BOTH,
        'channel_index_base': 1,
        'payload_bytes': PAYLOAD_BYTES_DEFAULT,
        'rxtx_labels': RXTX_LABELS_DEFAULT,
    }
    assert texts(annotations, ANN_CHECKSUM) == ['CRC ok (0x28)']
    assert texts(annotations, ANN_DIRECTION) == [
        'Direction: RX (uart rx channel)']


def test_validate_crc_off_reports_the_checksum_byte_without_checking_it():
    _, annotations = decode(link_frame(), options={'validate_crc': 'no'})
    assert texts(annotations, ANN_CHECKSUM) == ['CRC not validated (0x28)']
    assert texts(annotations, ANN_ERROR) == []
    assert texts(annotations, ANN_FRAME) == ['0xC8 12 bytes 0x14 Link stats']


def test_validate_crc_off_keeps_a_corrupt_frame_out_of_the_error_row():
    data = bytearray(link_frame())
    data[-1] ^= 0xFF
    _, annotations = decode(data, options={'validate_crc': 'no'})
    assert texts(annotations, ANN_CHECKSUM) == ['CRC not validated (0xD7)']
    assert texts(annotations, ANN_ERROR) == []
    assert texts(annotations, ANN_FRAME) == ['0xC8 12 bytes 0x14 Link stats']


def test_validate_crc_on_flags_a_corrupt_frame_and_keeps_its_fields():
    data = bytearray(link_frame())
    data[-1] ^= 0xFF
    _, annotations = decode(data)
    assert texts(annotations, ANN_CHECKSUM) == []
    assert texts(annotations, ANN_ERROR) == [
        'CRC error (expected 0x28, got 0xD7)']
    assert texts(annotations, ANN_FRAME) == [
        '0xC8 12 bytes 0x14 Link stats, CRC error']
    assert texts(annotations, ANN_FIELD)[0] == 'Uplink RSSI 1: -46dBm'


def test_field_units_offers_exactly_the_three_channel_forms():
    payload = harness.frame(0xC8, 0x16, RC_PAYLOAD)
    expected = {
        rc_channels.UNITS_BOTH: 'Ch 1: 1499us (990)',
        rc_channels.UNITS_RAW: 'Ch 1: 990',
        rc_channels.UNITS_ENGINEERING: 'Ch 1: 1499us',
    }
    for value in declared()['field_units']['values']:
        _, annotations = decode(payload, options={'field_units': value})
        assert texts(annotations, ANN_FIELD)[0] == expected[value]


def test_channel_index_base_offers_zero_and_one_based_numbering():
    payload = harness.frame(0xC8, 0x16, RC_PAYLOAD)
    for base in declared()['channel_index_base']['values']:
        _, annotations = decode(payload, options={'channel_index_base': base})
        fields = texts(annotations, ANN_FIELD)
        assert fields[0] == 'Ch %d: 1499us (990)' % (base + 0)
        assert fields[-1] == 'Ch %d: 2012us (1811) [at max]' % (base + 15)


def test_payload_bytes_is_off_by_default():
    _, annotations = decode(link_frame())
    assert not [text for text in texts(annotations, ANN_FIELD)
                if text.startswith('Payload +')]


def test_payload_bytes_annotates_every_payload_byte_in_its_own_span():
    data = link_frame()
    _, annotations = decode(data, options={'payload_bytes': 'yes'})
    characters = [packet[2][2] for packet in harness.uart_packets(data)
                  if packet[2][0] == 'DATA']
    fields = [entry for entry in annotations if entry[2] == ANN_FIELD]
    raw = [entry for entry in fields if entry[3].startswith('Payload +')]
    assert [entry[3] for entry in raw] == ['Payload +%d: 0x%02X'
                                           % (index, byte)
                                           for index, byte
                                           in enumerate(LINK_PAYLOAD)]
    payload = characters[3:-1]
    for entry, character in zip(raw, payload):
        assert entry[:2] == (character[1][0][1], character[1][-1][2])


def test_payload_bytes_works_on_an_extended_frame_without_routing_bytes():
    payload = bytes(bytearray.fromhex('01 02'))
    data = harness.frame(0xC8, 0x2C, payload, dest=0xEE, origin=0xC8)
    _, annotations = decode(data, options={'payload_bytes': 'yes'})
    raw = [text for text in texts(annotations, ANN_FIELD)
           if text.startswith('Payload +')]
    assert raw == ['Payload +0: 0x01', 'Payload +1: 0x02']


def test_rxtx_labels_names_the_uart_channel_of_the_frame():
    data = link_frame()
    _, received = decode(data, rxtx=0)
    _, transmitted = decode(data, rxtx=1)
    assert texts(received, ANN_DIRECTION) == [
        'Direction: RX (uart rx channel)']
    assert texts(transmitted, ANN_DIRECTION) == [
        'Direction: TX (uart tx channel)']


def test_rxtx_labels_off_leaves_the_direction_out():
    _, annotations = decode(link_frame(), options={'rxtx_labels': 'no'})
    assert texts(annotations, ANN_DIRECTION) == []


def test_the_direction_annotation_sits_on_the_address_byte():
    data = link_frame()
    _, annotations = decode(data, rxtx=1)
    address_bits = [packet[2][2][1] for packet in harness.uart_packets(data)
                    if packet[2][0] == 'DATA'][0]
    direction = [entry for entry in annotations
                 if entry[2] == ANN_DIRECTION][0]
    assert direction[:2] == (address_bits[0][1], address_bits[-1][2])


def test_an_unknown_choice_falls_back_to_the_declared_default():
    payload = rc_frame()
    _, annotations = decode(payload, options={'field_units': 'furlongs',
                                              'channel_index_base': 'first'})
    assert texts(annotations, ANN_FIELD)[0] == 'Ch 1: 1499us (990)'
    assert texts(annotations, ANN_FIELD)[-1] == 'Ch 16: 2012us (1811) [at max]'


def test_an_unrecognised_yes_or_no_value_counts_as_yes():
    payload = link_frame()
    _, annotations = decode(payload, options={'rxtx_labels': 'sometimes',
                                              'payload_bytes': 'perhaps'})
    assert texts(annotations, ANN_DIRECTION) == [
        'Direction: RX (uart rx channel)']
    assert 'Payload +0: 0x2E' in texts(annotations, ANN_FIELD)


def test_a_no_that_is_spelled_as_a_number_or_an_off_switch_is_respected():
    payload = link_frame()
    for value in ('no', 'No', 'false', 'off', '0'):
        _, annotations = decode(payload, options={'rxtx_labels': value})
        assert texts(annotations, ANN_DIRECTION) == [], value
