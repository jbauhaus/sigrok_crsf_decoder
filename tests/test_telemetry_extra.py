"""Remaining broadcast telemetry payloads: 0x03, 0x06, 0x0A-0x0E, 0x11-0x13,
0x1F and 0x22, plus the 0x2E ELRS status vendor extension.

The payloads are built from the values the specification gives each field,
not pasted hex, so a wrong scaling shows up as a readable number in a failure.
The repeated reading frames (RPM, temperature, voltages) are built with an
explicit reading count, because their payload length is whatever fits.
"""

import harness
from crsf import Decoder, frames
from crsf.pd import (ANN_ADDRESS, ANN_CHECKSUM, ANN_ERROR, ANN_FIELD,
                     ANN_FRAME, ANN_TYPE, ANN_WARNING)
from crsf.payloads import sensors

DEGREE = '\u00b0'
MICRO = '\u00b5'


def be(value, size, signed=False):
    """Big endian bytes of ``value``, the way every CRSF field is stored."""
    return int(value).to_bytes(size, 'big', signed=signed)


def gps_time_payload(year, month, day, hour, minute, second, millisecond):
    return (be(year, 2, True) + be(month, 1) + be(day, 1) + be(hour, 1)
            + be(minute, 1) + be(second, 1) + be(millisecond, 2))


def gps_extended_payload(fix, north, east, vertical, speed_accuracy,
                         track_accuracy, ellipsoid_altitude, horizontal,
                         vertical_accuracy, hdop, vdop):
    return (be(fix, 1) + be(north, 2, True) + be(east, 2, True)
            + be(vertical, 2, True) + be(speed_accuracy, 2, True)
            + be(track_accuracy, 2, True) + be(ellipsoid_altitude, 2, True)
            + be(horizontal, 2, True) + be(vertical_accuracy, 2, True)
            + be(0, 1) + be(hdop, 1) + be(vdop, 1))


def barometer_payload(pressure, temperature):
    return be(pressure, 4, True) + be(temperature, 4, True)


def magnetometer_payload(x, y, z):
    return be(x, 2, True) + be(y, 2, True) + be(z, 2, True)


def accel_gyro_payload(sample_time, gyro, accel, gyro_temperature):
    payload = be(sample_time, 4)
    for value in gyro:
        payload += be(value, 2, True)
    for value in accel:
        payload += be(value, 2, True)
    return payload + be(gyro_temperature, 2, True)


def esp_now_payload(seat, lap, lap_time_1, lap_time_2, free_text):
    def fixed(value, size):
        return value[:size].ljust(size, b'\x00')

    return (be(seat, 1) + be(lap, 1) + fixed(lap_time_1, 15)
            + fixed(lap_time_2, 15) + fixed(free_text, 20))


def mavlink_fc_payload(airspeed, base_mode, custom_mode, autopilot,
                       vehicle_type):
    return (be(airspeed, 2, True) + be(base_mode, 1) + be(custom_mode, 4)
            + be(autopilot, 1) + be(vehicle_type, 1))


def elrs_status_payload(bad, good, flags, message=b''):
    return be(bad, 1) + be(good, 2) + be(flags, 1) + message


def field_texts(frame_type, payload):
    entries, _ = sensors.decode(frame_type, payload)
    return tuple(entry.text for entry in entries)


def warnings(frame_type, payload):
    _, warnings_out = sensors.decode(frame_type, payload)
    return [texts[0] for _, texts in warnings_out]


def decode(data, flush=False):
    return harness.run(Decoder, harness.uart_packets(bytes(data)),
                       flush=flush)


def ann_texts(annotations, class_id):
    return [text for _, _, annotation_class, text in annotations
            if annotation_class == class_id]


CASES = (
    (0x03, gps_time_payload(2024, 10, 22, 13, 45, 7, 250),
     ('Year: 2024', 'Month: 10', 'Day: 22', 'Time: 13:45:07',
      'Millisecond: 250')),
    (0x06, gps_extended_payload(4, -1234, 250, -50, 120, 35, 150, 200, 300,
                                12, 20),
     ('Fix: GNSS + dead reckoning',
      'North speed: -1234cm/s',
      'East speed: 250cm/s',
      'Vertical speed: -50cm/s',
      'Speed accuracy: 120cm/s',
      'Track accuracy: 3.5%s' % DEGREE,
      'Ellipsoid altitude: 150m',
      'Horizontal accuracy: 200cm',
      'Vertical accuracy: 300cm',
      'HDOP: 1.2',
      'VDOP: 2.0')),
    (0x0A, be(1234, 2), ('Airspeed: 123.4km/h',)),
    (0x0B, be(0xEE, 2), ('Origin: CRSF transmitter module (0xEE)',)),
    (0x0C, be(0, 1) + be(0, 3, True) + be(1234, 3, True),
     ('Source id: 0 (motor 1)', 'RPM 1: 0rpm', 'RPM 2: 1234rpm')),
    (0x0D, be(0xEC, 1) + be(250, 2, True) + be(-50, 2, True),
     ('Source id: 236 (RX device temperature)', 'Temperature 1: 25.0%sC'
      % DEGREE, 'Temperature 2: -5.0%sC' % DEGREE)),
    (0x0E, be(1, 1) + be(3850, 2) + be(3810, 2) + be(4000, 2),
     ('Source id: 1 (cell voltages of battery 2)', 'Voltage 1: 3.850V',
      'Voltage 2: 3.810V', 'Voltage 3: 4.000V')),
    (0x11, barometer_payload(101325, 2150),
     ('Pressure: 101325Pa', 'Temperature: 21.50%sC' % DEGREE)),
    (0x12, magnetometer_payload(300, -150, 90),
     ('Field X: 100.0mG', 'Field Y: -50.0mG', 'Field Z: 30.0mG')),
    (0x13, accel_gyro_payload(123456, (16384, 0, -16384),
                              (8192, -8192, 0), -250),
     ('Sample time: 123456%s' % MICRO + 's',
      'Gyro X: 1000.03dps', 'Gyro Y: 0.00dps', 'Gyro Z: -1000.03dps',
      'Accel X: 4.000g', 'Accel Y: -4.000g', 'Accel Z: 0.000g',
      'Gyro temperature: -2.50%sC' % DEGREE)),
    (0x1F, mavlink_fc_payload(-100, 0x81, 0x00010203, 3, 2),
     ('Airspeed: -100 (raw)',
      'Base mode flags: 0x81',
      'Custom mode: 66051',
      'Autopilot: 3 (MAV_AUTOPILOT)',
      'Vehicle type: 2 (MAV_TYPE)')),
    (0x22, esp_now_payload(1, 3, b'01:23.456', b'', b'HELLO'),
     ('Seat position: 1', 'Current lap: 3', 'Lap time 1: 01:23.456',
      'Lap time 2: (empty)', 'Free text: HELLO')),
)


def test_every_type_decodes_its_hand_computed_fields():
    for frame_type, payload, expected in CASES:
        assert field_texts(frame_type, payload) == expected


def test_every_type_decodes_without_a_warning():
    for frame_type, payload, _ in CASES:
        assert warnings(frame_type, payload) == []


def test_the_gps_time_frame_names_an_unknown_fix_quality():
    payload = gps_extended_payload(9, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    assert field_texts(0x06, payload)[0] == 'Fix: unknown (9)'


def test_a_zero_dop_and_track_accuracy_are_not_negative():
    payload = gps_extended_payload(0, 0, 0, 0, 0, -1, 0, 0, 0, 0, 0)
    texts = field_texts(0x06, payload)
    assert texts[5] == 'Track accuracy: -0.1%s' % DEGREE
    assert texts[6] == 'Ellipsoid altitude: 0m'
    assert texts[9] == 'HDOP: 0.0'
    assert texts[10] == 'VDOP: 0.0'


def test_the_heartbeat_origin_is_a_device_address():
    assert field_texts(0x0B, be(0xC8, 2)) == (
        'Origin: Flight controller (0xC8)',)


def test_the_fixed_temperature_source_ids_are_named():
    payload = be(0xEE, 1) + be(200, 2, True)
    assert field_texts(0x0D, payload)[0] == (
        'Source id: 238 (TX device temperature)')
    payload = be(3, 1) + be(200, 2, True)
    assert field_texts(0x0D, payload)[0] == 'Source id: 3'


def test_a_voltage_source_above_the_cell_range_reports_source_voltages():
    payload = be(128, 1) + be(5000, 2)
    assert field_texts(0x0E, payload) == (
        'Source id: 128 (source voltages)', 'Voltage 1: 5.000V')


def test_the_rpm_readings_are_signed_24_bit_values():
    payload = be(0, 1) + be(-1500, 3, True) + be(2300, 3, True)
    assert field_texts(0x0C, payload)[1:] == ('RPM 1: -1500rpm',
                                              'RPM 2: 2300rpm')


def test_a_reading_left_over_from_a_repeated_frame_warns():
    payload = be(0, 1) + be(1500, 3, True) + b'\xAA'
    assert field_texts(0x0C, payload) == (
        'Source id: 0 (motor 1)', 'RPM 1: 1500rpm')
    assert warnings(0x0C, payload) == [
        'RPM has 1 undecoded payload byte after the source id and 1 reading']


def test_a_repeated_frame_without_a_source_id_warns():
    assert sensors.decode(0x0E, b'') == (
        [], [(None, ['Voltages need a source id byte, got 0 payload bytes',
                     'Short voltages'])])


def test_the_barometer_pressure_is_signed():
    assert field_texts(0x11, barometer_payload(-50, 0))[0] == 'Pressure: -50Pa'


def test_an_esp_now_lap_time_fills_its_whole_fifteen_byte_field():
    payload = esp_now_payload(0, 0, b'123456789012345', b'', b'')
    assert field_texts(0x22, payload)[2] == 'Lap time 1: 123456789012345'


def test_a_payload_shorter_than_the_documented_size_warns():
    assert warnings(0x13, b'\x00' * 17) == [
        'Accelerometer and gyroscope need 18 payload bytes, got 17']
    assert field_texts(0x13, b'\x00' * 17) == ()


def test_a_trailing_byte_keeps_the_readings_and_warns():
    payload = be(1234, 2) + b'\x00'
    assert field_texts(0x0A, payload) == ('Airspeed: 123.4km/h',)
    assert warnings(0x0A, payload) == [
        'Airspeed has 3 payload bytes, expected 2 (+1 trailing byte)']


def test_the_elrs_status_decodes_its_counts_flags_and_message():
    payload = elrs_status_payload(5, 1000, 0x0D, b'Model Mismatch\x00')
    assert field_texts(0x2E, payload) == (
        'Bad packets: 5', 'Good packets: 1000',
        'Flags: 0x0D (connected, model mismatch, armed)',
        'Message: Model Mismatch')
    assert warnings(0x2E, payload) == []


def test_an_elrs_status_without_a_set_flag_says_so():
    payload = elrs_status_payload(0, 0, 0)
    assert field_texts(0x2E, payload)[2] == 'Flags: 0x00 (none set)'


def test_an_elrs_status_without_a_message_has_three_fields():
    payload = elrs_status_payload(1, 2, 0x80)
    assert len(field_texts(0x2E, payload)) == 3


def test_a_short_elrs_status_warns_instead_of_raising():
    assert field_texts(0x2E, b'\x00\x00\x00') == ()
    assert warnings(0x2E, b'\x00\x00\x00') == [
        'ELRS status need 4 payload bytes, got 3']


def test_the_elrs_status_is_framed_with_a_destination_and_an_origin():
    data = harness.frame(0xEE, 0x2E, elrs_status_payload(0, 7, 0x01),
                         dest=0xC8, origin=0xEA)
    decoder, annotations = decode(data)
    assert ann_texts(annotations, ANN_FRAME) == [
        '0xEE 8 bytes 0x2E ELRS status']
    assert ann_texts(annotations, ANN_TYPE) == ['ELRS status (0x2E)']
    assert ann_texts(annotations, ANN_FIELD) == [
        'Bad packets: 0', 'Good packets: 7', 'Flags: 0x01 (connected)']
    assert decoder.state == 0


def test_a_valid_sensor_frame_annotates_no_warning_and_no_error():
    data = harness.frame(0xEC, 0x0A, CASES[2][1])
    decoder, annotations = decode(data)
    assert ann_texts(annotations, ANN_WARNING) == []
    assert ann_texts(annotations, ANN_ERROR) == []
    assert ann_texts(annotations, ANN_CHECKSUM) == [
        'CRC ok (0x%02X)' % harness.crc8(data[2:-1])]
    assert ann_texts(annotations, ANN_ADDRESS) == ['To CRSF receiver (0xEC)']
    assert ann_texts(annotations, ANN_FRAME) == ['0xEC 4 bytes 0x0A Airspeed']
    assert decoder.state == 0


def test_every_field_covers_the_payload_bytes_of_its_reading():
    frame_type, payload, expected = CASES[9]
    data = harness.frame(0xEC, frame_type, payload)
    packets = [packet for packet in harness.uart_packets(data)
               if packet[2][0] == 'DATA']
    entries, _ = sensors.decode(frame_type, payload)
    _, annotations = decode(data)
    decoded = [entry for entry in annotations if entry[2] == ANN_FIELD]
    assert tuple(entry[3] for entry in decoded) == expected
    for annotation, entry in zip(decoded, entries):
        first = packets[3 + entry.offset][2][2][1][0][1]
        last = packets[3 + entry.offset + entry.size - 1][2][2][1][-1][2]
        assert annotation[:2] == (first, last)


def test_every_extra_telemetry_type_names_an_implemented_handler():
    for frame_type, _, _ in CASES:
        spec = frames.get(frame_type)
        assert not spec.recognised_only
        assert spec.handler == 'sensors'
        assert hasattr(Decoder, 'decode_' + spec.handler)
    spec = frames.get(0x2E)
    assert not spec.recognised_only
    assert hasattr(Decoder, 'decode_' + spec.handler)
