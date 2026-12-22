"""RC channel payloads: 0x16, 0x17 and 0x18.

The expected channel values are the ones the committed ELRS capture carries;
the synthetic frames use an independent packer below, so a decoder bug in the
little-endian bit stream cannot agree with itself.
"""

import harness
from crsf import Decoder
from crsf.pd import ANN_FIELD, ANN_TYPE, ANN_WARNING
from crsf.payloads import rc_channels

RC_PAYLOAD = bytes(bytearray.fromhex(
    'DE F3 1E 2C C0 F7 0B F0 81 0F 7C E0 03 00 00 00 00 00 00 4C 7C E2'))
RC_CHANNELS = (990, 990, 176, 992, 191, 992, 992, 992, 992, 0, 0, 0, 0, 0,
               1811, 1811)


def texts(annotations, class_id):
    return [text for _, _, annotation_class, text in annotations
            if annotation_class == class_id]


def decode(data, options=None, **kwargs):
    packets = harness.uart_packets(bytes(data), **kwargs)
    return harness.run(Decoder, packets, options=options)


def payload_frame(frame_type, payload):
    return harness.frame(0xC8, frame_type, payload)


def pack_channels(channels, resolution):
    """Pack channel values into the little-endian bit stream the payload uses."""
    packed = 0
    for index, value in enumerate(channels):
        packed |= (value & ((1 << resolution) - 1)) << (index * resolution)
    return packed.to_bytes((len(channels) * resolution + 7) // 8, 'little')


def subset_payload(starting_channel, resolution, channels,
                   digital_switch=False):
    config = starting_channel | ((resolution - 10) << 5)
    if digital_switch:
        config |= 0x80
    return bytes(bytearray([config])) + pack_channels(channels, resolution)


def channel_numbers(annotations):
    return [int(text.split(':')[0].split(' ')[1])
            for text in texts(annotations, ANN_FIELD)]


def reference_unpack(data, resolution=11):
    """Unpack channels by shifting a bit accumulator, not by indexing bits."""
    values = []
    accumulator = 0
    available = 0
    for byte in bytearray(data):
        accumulator |= byte << available
        available += 8
        while available >= resolution:
            values.append(accumulator & ((1 << resolution) - 1))
            accumulator >>= resolution
            available -= resolution
    return values


def test_the_capture_payload_unpacks_to_the_golden_channel_values():
    assert rc_channels.unpack_11bit_channels(RC_PAYLOAD) == list(RC_CHANNELS)


def test_unpacking_agrees_with_an_independent_reference_unpacker():
    streams = [
        RC_PAYLOAD,
        bytes(bytearray(range(22))),
        bytes(bytearray([0xFF]) * 22),
        bytes(bytearray([0x00]) * 22),
    ]
    seed = 0x1234
    for _ in range(8):
        stream = bytearray()
        for _ in range(22):
            seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
            stream.append(seed >> 16 & 0xFF)
        streams.append(bytes(stream))
    for stream in streams:
        assert rc_channels.unpack_11bit_channels(stream) == \
            reference_unpack(stream)[:16]


def test_ticks_convert_to_pulse_widths_as_the_specification_says():
    assert rc_channels.ticks_to_us(992) == 1500.0
    assert rc_channels.ticks_to_us(172) == 987.5
    assert rc_channels.ticks_to_us(1811) == 2011.875
    assert rc_channels.ticks_to_us(0) == 880.0


def test_subset_ticks_convert_with_the_resolution_scale():
    for bits in rc_channels.SUBSET_RESOLUTIONS:
        centre = 512 << (bits - 10)
        assert rc_channels.subset_ticks_to_us(centre, bits) == 1500.0
        assert rc_channels.subset_scale(bits) == 2.0 ** (10 - bits)


def test_out_of_range_flags_mark_the_unreachable_and_the_rails():
    def flags(ticks, resolution=11):
        if resolution == 11:
            us = rc_channels.ticks_to_us(ticks)
        else:
            us = rc_channels.subset_ticks_to_us(ticks, resolution)
        return rc_channels.channel_flags(ticks, us)

    assert flags(0) == ('unreachable',)
    assert flags(171) == ('below min',)
    assert flags(172) == ()
    assert flags(992) == ()
    assert flags(1811) == ('at max',)
    assert flags(1812) == ('above max',)
    assert flags(512, 10) == ()
    assert flags(1024, 10) == ('above max',)


def test_a_centred_frame_annotates_all_sixteen_channels():
    payload = pack_channels([992] * 16, 11)
    _, annotations = decode(payload_frame(0x16, payload))
    assert texts(annotations, ANN_FIELD) == [
        'Ch %d: 1500us (992)' % number for number in range(1, 17)]


def test_the_capture_frame_annotates_one_based_channels():
    _, annotations = decode(payload_frame(0x16, RC_PAYLOAD))
    assert texts(annotations, ANN_TYPE) == ['RC channels packed (0x16)']
    assert channel_numbers(annotations) == list(range(1, 17))
    fields = texts(annotations, ANN_FIELD)
    assert fields[0] == 'Ch 1: 1499us (990)'
    assert fields[2] == 'Ch 3: 990us (176)'
    assert fields[9] == 'Ch 10: 880us (0) [unreachable]'
    assert fields[15] == 'Ch 16: 2012us (1811) [at max]'


def test_a_narrow_uart_data_width_is_reported_instead_of_half_decoded():
    for data_bits in (5, 6, 7):
        _, annotations = decode(payload_frame(0x16, RC_PAYLOAD),
                                data_bits=data_bits)
        assert texts(annotations, ANN_WARNING) == [
            'RC channels need 8 uart data bits, got %d' % data_bits]
        assert texts(annotations, ANN_FIELD) == []


def test_wider_uart_data_widths_keep_the_channel_boundaries():
    for data_bits in (8, 9):
        _, annotations = decode(payload_frame(0x16, RC_PAYLOAD),
                                data_bits=data_bits)
        assert texts(annotations, ANN_WARNING) == []
        assert texts(annotations, ANN_FIELD)[0] == 'Ch 1: 1499us (990)'


def test_a_narrow_uart_data_width_is_reported_for_subset_frames():
    payload = subset_payload(0, 11, [1024, 1024, 1024, 1024])
    _, annotations = decode(payload_frame(0x17, payload), data_bits=7)
    assert texts(annotations, ANN_WARNING) == [
        'RC subset channels need 8 uart data bits, got 7']


def test_the_channel_index_base_option_switches_to_zero_based_numbers():
    _, annotations = decode(payload_frame(0x16, RC_PAYLOAD),
                            options={'channel_index_base': 0})
    assert channel_numbers(annotations) == list(range(0, 16))
    assert texts(annotations, ANN_FIELD)[0] == 'Ch 0: 1499us (990)'


def test_the_field_units_option_selects_raw_or_engineering_values():
    _, raw = decode(payload_frame(0x16, RC_PAYLOAD),
                    options={'field_units': rc_channels.UNITS_RAW})
    assert texts(raw, ANN_FIELD)[0] == 'Ch 1: 990'
    _, engineering = decode(payload_frame(0x16, RC_PAYLOAD),
                           options={'field_units': rc_channels.UNITS_ENGINEERING})
    assert texts(engineering, ANN_FIELD)[0] == 'Ch 1: 1499us'


def test_an_unknown_field_units_option_falls_back_to_both():
    _, annotations = decode(payload_frame(0x16, RC_PAYLOAD),
                            options={'field_units': 'furlongs'})
    assert texts(annotations, ANN_FIELD)[0] == 'Ch 1: 1499us (990)'


def test_extreme_values_stay_inside_the_documented_range():
    payload = pack_channels([0, 171, 172, 1811, 2047] + [992] * 11, 11)
    _, annotations = decode(payload_frame(0x16, payload))
    fields = texts(annotations, ANN_FIELD)
    assert fields[0] == 'Ch 1: 880us (0) [unreachable]'
    assert fields[1] == 'Ch 2: 987us (171) [below min]'
    assert fields[2] == 'Ch 3: 988us (172)'
    assert fields[3] == 'Ch 4: 2012us (1811) [at max]'
    assert fields[4] == 'Ch 5: 2159us (2047) [above max]'


def test_each_channel_annotation_covers_exactly_its_eleven_bits():
    frame = payload_frame(0x16, RC_PAYLOAD)
    packets = [packet for packet in harness.uart_packets(frame)
               if packet[2][0] == 'DATA']
    payload_bits = [bit for packet in packets[3:3 + 22]
                    for bit in packet[2][2][1][:8]]
    _, annotations = decode(frame)
    channels = [entry for entry in annotations if entry[2] == ANN_FIELD]
    assert len(channels) == 16
    for index, (startsample, endsample, _, text) in enumerate(channels):
        first = payload_bits[index * 11]
        last = payload_bits[index * 11 + 10]
        assert (startsample, endsample) == (first[1], last[2]), text
    assert channels[0][1] < channels[1][0]
    assert payload_bits[10][1] > payload_bits[7][2]


def test_a_short_packed_payload_warns_instead_of_raising():
    _, annotations = decode(payload_frame(0x16, RC_PAYLOAD[:21]))
    assert texts(annotations, ANN_WARNING) == [
        'RC channels need 22 payload bytes, got 21']
    assert texts(annotations, ANN_FIELD) == []


def test_the_deprecated_eleven_bit_layout_uses_the_subset_conversion():
    payload = pack_channels([1024] * 16, 11)
    _, annotations = decode(payload_frame(0x18, payload))
    assert texts(annotations, ANN_TYPE) == [
        'RC channels packed 11 bit (0x18)']
    assert texts(annotations, ANN_FIELD)[0] == 'Ch 1: 1500us (1024)'


def test_subset_frames_are_annotated_at_every_documented_resolution():
    for bits in rc_channels.SUBSET_RESOLUTIONS:
        centre = 512 << (bits - 10)
        payload = subset_payload(0, bits, [centre] * 8)
        _, annotations = decode(payload_frame(0x17, payload))
        assert texts(annotations, ANN_TYPE) == [
            'Subset RC channels packed (0x17)']
        fields = texts(annotations, ANN_FIELD)
        assert fields[0] == ('Start channel 0, %d bit resolution, digital '
                             'switch clear' % bits)
        assert fields[1:] == ['Ch %d: 1500us (%d)' % (number, centre)
                              for number in range(1, 9)]


def test_a_subset_frame_starts_at_its_configured_channel():
    payload = subset_payload(4, 11, [1024, 1024, 1024])
    _, annotations = decode(payload_frame(0x17, payload))
    assert texts(annotations, ANN_FIELD)[1:] == [
        'Ch 5: 1500us (1024)', 'Ch 6: 1500us (1024)',
        'Ch 7: 1500us (1024)']


def test_a_zero_based_subset_frame_starts_at_the_configured_channel():
    payload = subset_payload(4, 11, [1024])
    _, annotations = decode(payload_frame(0x17, payload),
                            options={'channel_index_base': 0})
    assert texts(annotations, ANN_FIELD)[1] == 'Ch 4: 1500us (1024)'


def test_a_subset_configuration_byte_reports_the_digital_switch_flag():
    payload = subset_payload(0, 12, [1024, 1024], digital_switch=True)
    _, annotations = decode(payload_frame(0x17, payload))
    assert texts(annotations, ANN_FIELD)[0] == (
        'Start channel 0, 12 bit resolution, digital switch set')
    assert texts(annotations, ANN_WARNING) == []


def test_a_subset_payload_that_does_not_divide_evenly_warns():
    payload = subset_payload(0, 11, [1024, 1024])
    assert len(payload) == 4
    _, annotations = decode(payload_frame(0x17, payload))
    assert texts(annotations, ANN_FIELD)[1:] == [
        'Ch 1: 1500us (1024)', 'Ch 2: 1500us (1024)']
    assert texts(annotations, ANN_WARNING) == [
        'RC subset payload has 2 undecoded bit(s) after 11 bit channels']


def test_a_subset_frame_without_channel_bits_warns():
    _, annotations = decode(payload_frame(0x17, b'\x00'))
    assert texts(annotations, ANN_WARNING) == [
        'RC subset channels need at least 10 payload bits after the '
        'configuration byte, got 0']
    assert texts(annotations, ANN_FIELD) == [
        'Start channel 0, 10 bit resolution, digital switch clear']


def test_an_empty_subset_payload_warns_instead_of_raising():
    _, annotations = decode(payload_frame(0x17, b''))
    assert texts(annotations, ANN_WARNING) == [
        'RC subset channels need a configuration byte, got 0 payload bytes']
    assert texts(annotations, ANN_FIELD) == []


def test_subset_channel_spans_cover_their_own_bits_at_thirteen_bits():
    payload = subset_payload(0, 13, [4096, 4000, 3900])
    frame = payload_frame(0x17, payload)
    packets = [packet for packet in harness.uart_packets(frame)
               if packet[2][0] == 'DATA']
    payload_bits = [bit for packet in packets[3:]
                    for bit in packet[2][2][1][:8]]
    channel_bits = payload_bits[8:]
    _, annotations = decode(frame)
    channels = [entry for entry in annotations if entry[2] == ANN_FIELD][1:]
    assert len(channels) == 3
    for index, (startsample, endsample, _, text) in enumerate(channels):
        first = channel_bits[index * 13]
        last = channel_bits[index * 13 + 12]
        assert (startsample, endsample) == (first[1], last[2]), text
