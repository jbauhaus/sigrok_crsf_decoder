"""Core telemetry payloads: 0x02, 0x07, 0x08, 0x09, 0x1E, 0x21 and 0x23.

The payloads are built from the values the specification gives each field, not
pasted hex, so a wrong scaling shows up as a readable number in a failure. The
logarithmic vertical speed of the three byte barometric frame is checked
against the specification's own unpacking function, written out again below.
"""

import math

import harness
from crsf import Decoder, frames
from crsf.pd import (ANN_CHECKSUM, ANN_ERROR, ANN_FIELD, ANN_FRAME, ANN_TYPE,
                     ANN_WARNING)
from crsf.payloads import telemetry

DEGREE = '\u00b0'


def be(value, size, signed=False):
    """Big endian bytes of ``value``, the way every CRSF field is stored."""
    return int(value).to_bytes(size, 'big', signed=signed)


def gps_payload(latitude, longitude, groundspeed, heading, altitude,
                satellites):
    return (be(latitude, 4, True) + be(longitude, 4, True)
            + be(groundspeed, 2) + be(heading, 2) + be(altitude, 2)
            + be(satellites, 1))


def gps_home_payload(latitude, longitude, altitude):
    return be(latitude, 4, True) + be(longitude, 4, True) + be(altitude, 2)


def battery_payload(voltage, current, capacity, remaining, sensor_id=None):
    payload = (be(voltage, 2) + be(current, 2) + be(capacity, 3)
               + be(remaining, 1))
    if sensor_id is not None:
        payload += be(sensor_id, 1)
    return payload


def baro_payload(altitude, vertical_speed):
    """The three byte frame of the specification: a log packed speed byte."""
    return be(altitude, 2) + be(vertical_speed, 1, True)


def baro_linear_payload(altitude, vertical_speed):
    """The four byte frame ExpressLRS sends: a linear 16 bit speed."""
    return be(altitude, 2) + be(vertical_speed, 2, True)


def attitude_payload(pitch, roll, yaw):
    return be(pitch, 2, True) + be(roll, 2, True) + be(yaw, 2, True)


def spec_vario_cm_s(packed):
    """The specification's logarithmic unpacking, written out again here."""
    linearity = 100
    range_constant = 0.026
    magnitude = int(round((math.exp(abs(packed) * range_constant) - 1)
                          * linearity))
    return -magnitude if packed < 0 else magnitude


def field_texts(frame_type, payload):
    entries, _ = telemetry.decode(frame_type, payload)
    return tuple(entry.text for entry in entries)


def warnings(frame_type, payload):
    _, warnings_out = telemetry.decode(frame_type, payload)
    return [texts[0] for _, texts in warnings_out]


def decode(data, flush=False):
    return harness.run(Decoder, harness.uart_packets(bytes(data)),
                       flush=flush)


def ann_texts(annotations, class_id):
    return [text for _, _, annotation_class, text in annotations
            if annotation_class == class_id]


CASES = (
    (0x02, gps_payload(524262000, 10240000, 618, 9000, 1250, 12),
     ('Latitude: 52.4262000%s' % DEGREE,
      'Longitude: 1.0240000%s' % DEGREE,
      'Groundspeed: 61.8km/h',
      'Heading: 90.00%s' % DEGREE,
      'Altitude: 250m',
      'Satellites: 12')),
    (0x07, be(-250, 2, True), ('Vertical speed: -250cm/s',)),
    (0x08, battery_payload(120, 250, 1234, 87),
     ('Voltage: 12.0V', 'Current: 25.0A', 'Capacity used: 1234mAh',
      'Remaining: 87%')),
    (0x09, baro_payload(10000, 10),
     ('Altitude: 0.0m', 'Vertical speed: 30cm/s')),
    (0x1E, attitude_payload(16384, -16384, 9000),
     ('Pitch: 93.87%s' % DEGREE, 'Roll: -93.87%s' % DEGREE,
      'Yaw: 51.57%s' % DEGREE)),
    (0x21, b'ANGLE\x00', ('Flight mode: ANGLE',)),
    (0x23, gps_home_payload(524262000, 10240000, 415),
     ('Latitude: 52.4262000%s' % DEGREE,
      'Longitude: 1.0240000%s' % DEGREE, 'Altitude: -585m')),
)


def test_every_type_decodes_its_hand_computed_fields():
    for frame_type, payload, expected in CASES:
        assert field_texts(frame_type, payload) == expected


def test_every_type_decodes_without_a_warning():
    for frame_type, payload, _ in CASES:
        assert warnings(frame_type, payload) == []


def test_the_gps_altitude_undoes_the_thousand_metre_offset():
    payload = gps_payload(0, 0, 0, 0, 0, 0)
    assert field_texts(0x02, payload)[4] == 'Altitude: -1000m'
    payload = gps_payload(0, 0, 0, 0, 1000, 0)
    assert field_texts(0x02, payload)[4] == 'Altitude: 0m'
    payload = gps_payload(0, 0, 0, 0, 65535, 0)
    assert field_texts(0x02, payload)[4] == 'Altitude: 64535m'


def test_south_west_coordinates_keep_their_sign():
    payload = gps_payload(-338688000, -1512093000, 0, 35999, 0, 0)
    texts = field_texts(0x02, payload)
    assert texts[0] == 'Latitude: -33.8688000%s' % DEGREE
    assert texts[1] == 'Longitude: -151.2093000%s' % DEGREE
    assert texts[3] == 'Heading: 359.99%s' % DEGREE


def test_a_zero_position_is_not_a_negative_zero():
    payload = gps_payload(0, 0, 0, 0, 1000, 0)
    texts = field_texts(0x02, payload)
    assert texts[0] == 'Latitude: 0.0000000%s' % DEGREE
    assert texts[1] == 'Longitude: 0.0000000%s' % DEGREE
    assert texts[2] == 'Groundspeed: 0.0km/h'


def test_the_gps_groundspeed_is_a_tenth_of_a_kilometre_per_hour():
    payload = gps_payload(0, 0, 65535, 0, 1000, 0)
    assert field_texts(0x02, payload)[2] == 'Groundspeed: 6553.5km/h'


def test_the_variometer_reports_a_signed_speed():
    assert field_texts(0x07, be(250, 2, True)) == ('Vertical speed: 250cm/s',)
    assert field_texts(0x07, be(-1, 2, True)) == ('Vertical speed: -1cm/s',)
    assert field_texts(0x07, be(0, 2, True)) == ('Vertical speed: 0cm/s',)


def test_the_battery_voltage_and_current_use_a_tenth_of_a_unit():
    texts = field_texts(0x08, battery_payload(65535, 1, 0, 0))
    assert texts[0] == 'Voltage: 6553.5V'
    assert texts[1] == 'Current: 0.1A'
    assert texts[2] == 'Capacity used: 0mAh'
    assert texts[3] == 'Remaining: 0%'


def test_the_battery_capacity_is_a_24_bit_count():
    payload = battery_payload(0, 0, 0xFFFFFF, 100)
    assert field_texts(0x08, payload)[2] == 'Capacity used: 16777215mAh'


def test_the_battery_frame_accepts_the_optional_sensor_id():
    payload = battery_payload(120, 250, 1234, 87, sensor_id=2)
    assert field_texts(0x08, payload)[-1] == 'Sensor id: 2'
    assert warnings(0x08, payload) == []


def test_a_battery_frame_one_byte_too_long_keeps_its_readings_and_warns():
    payload = battery_payload(120, 250, 1234, 87, sensor_id=0) + b'\x00'
    assert field_texts(0x08, payload)[-1] == 'Sensor id: 0'
    assert warnings(0x08, payload) == [
        'Battery sensor has 10 payload bytes, expected 8 or 9 '
        '(+1 trailing byte)']


def test_the_baro_frame_decodes_decimetres_below_the_metre_bit():
    payload = baro_payload(10000, 0)
    assert field_texts(0x09, payload)[0] == 'Altitude: 0.0m'
    payload = baro_payload(32767, 0)
    assert field_texts(0x09, payload)[0] == 'Altitude: 2276.7m'


def test_the_baro_frame_decodes_metres_when_the_metre_bit_is_set():
    payload = baro_payload(0x8000, 0)
    assert field_texts(0x09, payload)[0] == 'Altitude: 0m'
    payload = baro_payload(0x8000 | 123, 0)
    assert field_texts(0x09, payload)[0] == 'Altitude: 123m'


def test_the_baro_altitude_floor_is_minus_one_thousand_metres():
    assert field_texts(0x09, baro_payload(0, 0))[0] == 'Altitude: -1000.0m'


def test_the_baro_vertical_speed_uses_the_logarithmic_scale():
    for packed in (0, 1, 10, -10, 100, 127, -128):
        payload = baro_payload(10000, packed)
        expected = 'Vertical speed: %dcm/s' % spec_vario_cm_s(packed)
        assert field_texts(0x09, payload)[1] == expected


def test_the_expresslrs_baro_frame_has_a_linear_vertical_speed():
    payload = baro_linear_payload(0x8000 | 150, -250)
    assert field_texts(0x09, payload) == ('Altitude: 150m',
                                          'Vertical speed: -250cm/s')
    assert warnings(0x09, payload) == []


def test_the_attitude_angles_use_a_100_microradian_lsb():
    payload = attitude_payload(16384, -16384, 0)
    texts = field_texts(0x1E, payload)
    assert texts[0] == 'Pitch: 93.87%s' % DEGREE
    assert texts[1] == 'Roll: -93.87%s' % DEGREE
    assert texts[2] == 'Yaw: 0.00%s' % DEGREE
    assert telemetry.attitude_degrees(16384) == math.degrees(16384 * 1e-4)


def test_the_attitude_frame_covers_the_full_int16_scale():
    payload = attitude_payload(32767, -32768, -1)
    texts = field_texts(0x1E, payload)
    assert texts[0] == 'Pitch: 187.74%s' % DEGREE
    assert texts[1] == 'Roll: -187.75%s' % DEGREE
    assert texts[2] == 'Yaw: -0.01%s' % DEGREE


def test_the_flight_mode_is_a_null_terminated_string():
    payload = b'ANGLE\x00LEFT OVER'
    assert field_texts(0x21, payload) == ('Flight mode: ANGLE',)
    assert warnings(0x21, payload) == []


def test_an_empty_flight_mode_string_is_labelled():
    assert field_texts(0x21, b'\x00') == ('Flight mode: (empty)',)


def test_a_flight_mode_longer_than_the_documented_sixteen_bytes_warns():
    payload = b'A' * 32
    expected = 'Flight mode: %s' % payload.decode()
    assert field_texts(0x21, payload) == (expected,)
    assert warnings(0x21, payload) == [
        'Flight mode has 32 payload bytes, expected up to 16']


def test_an_invalid_utf8_flight_mode_is_replaced_not_raised():
    assert field_texts(0x21, b'\xff\xfe\x00') == (
        'Flight mode: \ufffd\ufffd',)


def test_an_empty_flight_mode_payload_warns_instead_of_raising():
    assert telemetry.decode(0x21, b'') == (
        [], [(None, ['Flight mode need 1 payload byte, got 0',
                     'Short flight mode'])])


def test_the_gps_home_frame_reuses_the_position_and_altitude_scaling():
    payload = gps_home_payload(-338688000, -1512093000, 0)
    assert field_texts(0x23, payload) == (
        'Latitude: -33.8688000%s' % DEGREE,
        'Longitude: -151.2093000%s' % DEGREE,
        'Altitude: -1000m')


def test_a_payload_shorter_than_the_documented_size_warns():
    payload = gps_payload(524262000, 10240000, 618, 0, 0, 0)[:10]
    assert telemetry.decode(0x02, payload) == (
        [], [(None, ['GPS need 15 payload bytes, got 10', 'Short gps'])])
    assert warnings(0x09, be(10000, 2)) == [
        'Barometric altitude and vertical speed need 3 payload bytes, got 2']


def test_a_trailing_byte_keeps_the_readings_and_warns():
    payload = gps_payload(524262000, 10240000, 618, 9000, 1250, 12) + b'\x00'
    assert field_texts(0x02, payload) == CASES[0][2]
    assert warnings(0x02, payload) == [
        'GPS has 16 payload bytes, expected 15 (+1 trailing byte)']


def test_an_unlisted_type_is_not_decoded():
    assert telemetry.decode(0x99, b'\x00' * 15) == ([], [])


def test_every_field_covers_the_payload_bytes_of_its_reading():
    payload = gps_payload(524262000, 10240000, 618, 9000, 1250, 12)
    data = harness.frame(0xC8, 0x02, payload)
    packets = [packet for packet in harness.uart_packets(data)
               if packet[2][0] == 'DATA']
    entries, _ = telemetry.decode(0x02, payload)
    _, annotations = decode(data)
    decoded = [entry for entry in annotations if entry[2] == ANN_FIELD]
    assert tuple(entry[3] for entry in decoded) == CASES[0][2]
    for annotation, entry in zip(decoded, entries):
        first = packets[3 + entry.offset][2][2][1][0][1]
        last = packets[3 + entry.offset + entry.size - 1][2][2][1][-1][2]
        assert annotation[:2] == (first, last)


def test_a_valid_telemetry_frame_annotates_no_warning_and_no_error():
    data = harness.frame(0xEC, 0x02, CASES[0][1])
    decoder, annotations = decode(data)
    assert ann_texts(annotations, ANN_WARNING) == []
    assert ann_texts(annotations, ANN_ERROR) == []
    assert ann_texts(annotations, ANN_CHECKSUM) == [
        'CRC ok (0x%02X)' % harness.crc8(data[2:-1])]
    assert ann_texts(annotations, ANN_TYPE) == ['GPS (0x02)']
    assert ann_texts(annotations, ANN_FRAME) == ['0xEC 17 bytes 0x02 GPS']
    assert decoder.state == 0


def test_a_telemetry_frame_one_byte_too_long_warns_in_the_errors_row():
    data = harness.frame(0xEC, 0x02, CASES[0][1] + b'\x00')
    _, annotations = decode(data)
    assert ann_texts(annotations, ANN_WARNING) == [
        'GPS has 16 payload bytes, expected 15 (+1 trailing byte)']


def test_an_empty_telemetry_payload_warns_instead_of_raising():
    data = harness.frame(0xEC, 0x02, b'')
    _, annotations = decode(data)
    assert ann_texts(annotations, ANN_FIELD) == []
    assert ann_texts(annotations, ANN_WARNING) == [
        'GPS need 15 payload bytes, got 0']


def test_every_core_telemetry_type_names_an_implemented_handler():
    for frame_type in (0x02, 0x07, 0x08, 0x09, 0x1E, 0x21, 0x23):
        spec = frames.get(frame_type)
        assert not spec.recognised_only
        assert hasattr(Decoder, 'decode_' + spec.handler)
