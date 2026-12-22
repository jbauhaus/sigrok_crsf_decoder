"""Link statistics family: 0x14, 0x15, 0x1C and 0x1D.

The pure payload decoder is tested against hand-computed texts, and the
decoder is exercised through the harness so the handler registry, the per-byte
spans and the warning row are covered too.
"""

import harness
from crsf import Decoder, frames
from crsf.payloads import link_stats
from crsf.pd import (ANN_CHECKSUM, ANN_ERROR, ANN_FIELD, ANN_FRAME, ANN_TYPE,
                     ANN_WARNING)

LINK_PAYLOAD = bytes(bytearray.fromhex('2E 00 64 0E 00 04 02 00 00 00'))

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

RX_PAYLOAD = bytes(bytearray.fromhex('2E 64 5A 0A 0C'))
RX_EXTENDED = bytes(bytearray.fromhex('2E 64 5A 0A 0C 05 01'))
TX_PAYLOAD = bytes(bytearray.fromhex('2E 64 5A 0A 0C 32'))
TX_EXTENDED = bytes(bytearray.fromhex('2E 64 5A 0A 0C 32 03 00'))

RX_FIELDS = (
    'Antenna 1 RSSI: -46dBm',
    'Link RSSI: 100%',
    'Link Quality: 90%',
    'SNR: 10dB',
    'RF Power: 12dBm',
)

TX_FIELDS = RX_FIELDS[:4] + ('RF Power: 12dBm', 'FPS: 500')


def field_texts(frame_type, data):
    entries, _ = link_stats.decode(frame_type, data)
    return tuple(entry.text for entry in entries)


def warnings(frame_type, data):
    _, warnings_out = link_stats.decode(frame_type, data)
    return [texts[0] for _, texts in warnings_out]


def decode(data, flush=False):
    return harness.run(Decoder, harness.uart_packets(bytes(data)),
                       flush=flush)


def ann_texts(annotations, class_id):
    return [text for _, _, annotation_class, text in annotations
            if annotation_class == class_id]


def test_the_committed_link_frame_decodes_its_ten_fields():
    assert field_texts(link_stats.LINK_STATISTICS, LINK_PAYLOAD) == LINK_FIELDS


def test_a_complete_link_frame_produces_no_warnings():
    assert warnings(link_stats.LINK_STATISTICS, LINK_PAYLOAD) == []


def test_rssi_is_a_negated_magnitude_and_snr_is_signed():
    payload = bytes(bytearray.fromhex('00 FF 00 F6 01 02 00 00 00 F6'))
    texts = field_texts(link_stats.LINK_STATISTICS, payload)
    assert texts[0] == 'Uplink RSSI 1: 0dBm'
    assert texts[1] == 'Uplink RSSI 2: -255dBm'
    assert texts[3] == 'Uplink SNR: -10dB'
    assert texts[9] == 'Downlink SNR: -10dB'


def test_never_prints_a_negative_zero_reading():
    payload = bytes(bytearray(10))
    assert field_texts(link_stats.LINK_STATISTICS, payload)[0] == \
        'Uplink RSSI 1: 0dBm'


def test_link_quality_is_a_percentage():
    payload = bytes(bytearray.fromhex('00 00 63 00 00 00 00 00 07 00'))
    texts = field_texts(link_stats.LINK_STATISTICS, payload)
    assert texts[2] == 'Uplink Link Quality: 99%'
    assert texts[8] == 'Downlink Link Quality: 7%'


def test_the_tx_power_enum_follows_the_spec_order():
    expected = ('0mW', '10mW', '25mW', '100mW', '500mW', '1000mW', '2000mW',
                '250mW', '50mW')
    assert tuple(link_stats.rf_power_text(index)
                 for index in range(9)) == expected


def test_a_tx_power_index_past_the_table_is_labelled_unknown():
    assert link_stats.rf_power_text(9) == 'unknown (9)'
    assert link_stats.rf_power_text(255) == 'unknown (255)'


def test_the_rf_profile_enum_follows_the_spec_order():
    assert tuple(link_stats.rf_profile_text(index) for index in range(3)) == \
        ('4fps', '50fps', '150fps')
    assert link_stats.rf_profile_text(5) == 'unknown (5)'


def test_the_antenna_index_is_reported_one_based():
    assert link_stats.antenna_text(0) == '1'
    assert link_stats.antenna_text(1) == '2'
    assert link_stats.antenna_text(4) == 'unknown (4)'


def test_unmapped_enum_indexes_are_labelled_but_not_warned():
    payload = bytes(bytearray.fromhex('2E 00 64 0E 03 05 0C 00 00 00'))
    texts = field_texts(link_stats.LINK_STATISTICS, payload)
    assert texts[4] == 'Active Antenna: unknown (3)'
    assert texts[5] == 'RF Profile: unknown (5)'
    assert texts[6] == 'Uplink TX Power: unknown (12)'
    assert warnings(link_stats.LINK_STATISTICS, payload) == []


def test_the_repeater_frame_uses_the_uplink_downlink_layout():
    assert field_texts(link_stats.LINK_STATISTICS_REPEATER, LINK_PAYLOAD) == \
        LINK_FIELDS


def test_the_rx_frame_has_a_five_byte_form():
    assert field_texts(link_stats.LINK_STATISTICS_RX, RX_PAYLOAD) == RX_FIELDS
    assert warnings(link_stats.LINK_STATISTICS_RX, RX_PAYLOAD) == []


def test_the_rx_frame_extends_to_seven_bytes_with_antenna_two():
    texts = field_texts(link_stats.LINK_STATISTICS_RX, RX_EXTENDED)
    assert texts == RX_FIELDS + ('Antenna 2 RSSI: -5dBm', 'Active Antenna: 2')
    assert warnings(link_stats.LINK_STATISTICS_RX, RX_EXTENDED) == []


def test_the_tx_frame_has_a_six_byte_form():
    assert field_texts(link_stats.LINK_STATISTICS_TX, TX_PAYLOAD) == TX_FIELDS
    assert warnings(link_stats.LINK_STATISTICS_TX, TX_PAYLOAD) == []


def test_the_tx_frame_extends_to_eight_bytes_with_antenna_two():
    texts = field_texts(link_stats.LINK_STATISTICS_TX, TX_EXTENDED)
    assert texts == TX_FIELDS + ('Antenna 2 RSSI: -3dBm', 'Active Antenna: 1')
    assert warnings(link_stats.LINK_STATISTICS_TX, TX_EXTENDED) == []


def test_the_tx_frame_reports_the_frame_rate_in_units_of_ten():
    payload = bytes(bytearray.fromhex('00 00 00 00 00 0A'))
    assert field_texts(link_stats.LINK_STATISTICS_TX, payload)[5] == 'FPS: 100'


def test_a_payload_one_byte_too_long_keeps_its_fields_and_warns():
    payload = LINK_PAYLOAD + b'\x00'
    assert field_texts(link_stats.LINK_STATISTICS, payload) == LINK_FIELDS
    assert warnings(link_stats.LINK_STATISTICS, payload) == [
        'Link statistics has 11 payload bytes, expected 10 '
        '(+1 trailing byte)']


def test_a_payload_between_the_rx_forms_decodes_the_shorter_one():
    payload = RX_PAYLOAD + b'\x00'
    assert field_texts(link_stats.LINK_STATISTICS_RX, payload) == RX_FIELDS
    assert warnings(link_stats.LINK_STATISTICS_RX, payload) == [
        'Link statistics RX has 6 payload bytes, expected 5 or 7 '
        '(+1 trailing byte)']


def test_two_trailing_bytes_are_pluralised():
    payload = LINK_PAYLOAD + b'\x00\x00'
    assert warnings(link_stats.LINK_STATISTICS, payload) == [
        'Link statistics has 12 payload bytes, expected 10 '
        '(+2 trailing bytes)']


def test_a_short_payload_decodes_nothing_and_warns():
    assert link_stats.decode(link_stats.LINK_STATISTICS_RX, b'\x2E\x64') == \
        ([], [(None, ['Link statistics RX need 5 payload bytes, got 2',
                      'Short link statistics rx'])])


def test_an_unlisted_type_is_not_decoded():
    assert link_stats.decode(0x99, LINK_PAYLOAD) == ([], [])


def test_every_field_is_attributed_to_its_own_payload_byte():
    entries, _ = link_stats.decode(link_stats.LINK_STATISTICS, LINK_PAYLOAD)
    assert [entry.offset for entry in entries] == list(range(10))
    assert set(entry.size for entry in entries) == {1}


def test_the_decoder_annotates_every_field_on_its_own_byte():
    data = harness.frame(0xC8, 0x14, LINK_PAYLOAD)
    packets = [packet for packet in harness.uart_packets(data)
               if packet[2][0] == 'DATA'][3:13]
    _, annotations = decode(data)
    fields = [entry for entry in annotations if entry[2] == ANN_FIELD]
    assert tuple(entry[3] for entry in fields) == LINK_FIELDS
    for entry, packet in zip(fields, packets):
        bits = packet[2][2][1]
        assert entry[:2] == (bits[0][1], bits[-1][2])


def test_a_valid_link_frame_annotates_no_warning_and_no_error():
    data = harness.frame(0xC8, 0x14, LINK_PAYLOAD)
    decoder, annotations = decode(data)
    assert ann_texts(annotations, ANN_WARNING) == []
    assert ann_texts(annotations, ANN_ERROR) == []
    assert ann_texts(annotations, ANN_CHECKSUM) == [
        'CRC ok (0x%02X)' % harness.crc8(data[2:-1])]
    assert ann_texts(annotations, ANN_FRAME) == ['0xC8 12 bytes 0x14 Link stats']
    assert decoder.state == 0


def test_the_repeater_frame_is_named_as_a_repeater():
    data = harness.frame(0xEC, 0x15, LINK_PAYLOAD)
    _, annotations = decode(data)
    assert ann_texts(annotations, ANN_TYPE) == ['Link statistics repeater (0x15)']
    assert ann_texts(annotations, ANN_FRAME) == ['0xEC 12 bytes 0x15 Link stats rpt']
    assert tuple(ann_texts(annotations, ANN_FIELD)) == LINK_FIELDS


def test_the_rx_frame_is_decoded_through_its_handler():
    data = harness.frame(0xEE, 0x1C, RX_EXTENDED)
    _, annotations = decode(data)
    assert ann_texts(annotations, ANN_TYPE) == ['Link statistics RX (0x1C)']
    assert tuple(ann_texts(annotations, ANN_FIELD)) == RX_FIELDS + (
        'Antenna 2 RSSI: -5dBm', 'Active Antenna: 2')
    assert ann_texts(annotations, ANN_WARNING) == []


def test_the_tx_frame_is_decoded_through_its_handler():
    data = harness.frame(0xEC, 0x1D, TX_PAYLOAD)
    _, annotations = decode(data)
    assert ann_texts(annotations, ANN_TYPE) == ['Link statistics TX (0x1D)']
    assert tuple(ann_texts(annotations, ANN_FIELD)) == TX_FIELDS
    assert ann_texts(annotations, ANN_CHECKSUM) == [
        'CRC ok (0x%02X)' % harness.crc8(data[2:-1])]


def test_a_trailing_byte_warns_on_the_payload_span():
    data = harness.frame(0xC8, 0x14, LINK_PAYLOAD + b'\x00')
    _, annotations = decode(data)
    payload_spans = [entry[:2] for entry in annotations
                     if entry[2] == ANN_FIELD]
    warning = [entry for entry in annotations if entry[2] == ANN_WARNING][0]
    assert warning[3].startswith('Link statistics has 11 payload bytes')
    assert warning[0] >= payload_spans[0][0]
    assert warning[1] >= payload_spans[-1][1]


def test_the_whole_family_names_an_implemented_handler():
    for frame_type in (0x14, 0x15, 0x1C, 0x1D):
        spec = frames.get(frame_type)
        assert not spec.recognised_only
        assert hasattr(Decoder, 'decode_' + spec.handler)
