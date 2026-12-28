##
## This file is part of the libsigrokdecode project.
##
## Copyright (C) 2023 James Cordell <james@cordell.org.uk>
##
## This program is free software; you can redistribute it and/or modify
## it under the terms of the GNU General Public License as published by
## the Free Software Foundation; either version 2 of the License, or
## (at your option) any later version.
##
## This program is distributed in the hope that it will be useful,
## but WITHOUT ANY WARRANTY; without even the implied warranty of
## MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
## GNU General Public License for more details.
##
## You should have received a copy of the GNU General Public License
## along with this program; if not, see <http://www.gnu.org/licenses/>.
##

"""Sensor telemetry payloads: 0x03, 0x06, 0x0A-0x0E, 0x11-0x13, 0x1F, 0x22
and the 0x2E ELRS status vendor extension.

The scalings are the ones the TBS CRSF specification gives for each type:

- ``0x03`` GPS time: a signed year, month, day, hour, minute and second, and a
  millisecond, i.e. the time a u-blox time pulse belongs to.
- ``0x06`` GPS extended: fix quality, north/east/vertical speeds and their
  accuracies, ellipsoid altitude, horizontal and vertical accuracy, and the
  horizontal and vertical dilution of precision in units of 0.1. The
  specification describes the track accuracy as "degrees scaled with 1e-1
  degrees times 10", which contradicts itself; it is decoded as a 0.1 degree
  LSB because every other accuracy field of the frame is a tenth of its
  displayed unit.
- ``0x0A`` airspeed: 0.1 km/h per count.
- ``0x0B`` heartbeat: the 16 bit address of the device that sent it.
- ``0x0C`` RPM, ``0x0D`` temperature and ``0x0E`` voltages: a source id
  followed by repeated readings, three bytes and signed for RPM, two bytes and
  signed in tenths of a degree Celsius for temperature, two bytes and unsigned
  in millivolts for voltages. The reading count is whatever fits, so the
  layout is validated per repetition rather than against one size.
- ``0x11`` barometer: pressure in pascals and temperature in centidegrees,
  both signed 32 bit.
- ``0x12`` magnetometer: three signed 16 bit field strengths whose LSB is
  three milligauss, so the display divides by three.
- ``0x13`` accelerometer and gyroscope: a microsecond sample time, three gyro
  axes with an LSB of ``INT16_MAX / 2000`` degrees per second, three accel
  axes with an LSB of ``INT16_MAX / 16`` g, and the gyro temperature in
  centidegrees.
- ``0x1F`` MAVLink flight controller: an airspeed the specification leaves
  unscaled, the MAVLink base mode flags, the custom mode and the autopilot and
  vehicle type ids. The decoder prints those ids rather than carrying a copy
  of the MAVLink enumerations, which grow with every MAVLink release.
- ``0x22`` ESP_NOW: a seat position, the current lap, two 15 character lap
  times and a 20 character free text field, each null terminated inside its
  own fixed width.
- ``0x2E`` ELRS status: a bad packet count, a big endian good packet count,
  the status flag byte and a null terminated warning message. It is a vendor
  extension with no fixed length, so it is decoded on its own.

A value is never printed as a negative zero, and an unusable byte count is a
warning rather than an exception."""

import collections

from .. import addresses
from .. import fields
from . import Field, fit_payload, frame_label

GPS_TIME = 0x03
GPS_EXTENDED = 0x06
AIRSPEED = 0x0A
HEARTBEAT = 0x0B
RPM = 0x0C
TEMPERATURE = 0x0D
VOLTAGES = 0x0E
BAROMETER = 0x11
MAGNETOMETER = 0x12
ACCEL_GYRO = 0x13
MAVLINK_FC = 0x1F
ESP_NOW = 0x22
ELRS_STATUS = 0x2E

AIRSPEED_SCALE = 10.0
AIRSPEED_DECIMALS = 1

GPS_FIX_TYPES = ('no fix', 'dead reckoning only', '2D fix', '3D fix',
                 'GNSS + dead reckoning', 'time only fix')
GPS_TRACK_ACCURACY_SCALE = 10.0
GPS_DOP_SCALE = 10.0
GPS_DOP_DECIMALS = 1

TEMPERATURE_SCALE = 10.0
TEMPERATURE_DECIMALS = 1
VOLTAGE_SCALE = 1000.0
VOLTAGE_DECIMALS = 3
VOLTAGE_CELL_SOURCE_MAX = 127

BARO_TEMPERATURE_SCALE = 100.0
BARO_TEMPERATURE_DECIMALS = 2

MAGNETOMETER_SCALE = 3.0
MAGNETOMETER_DECIMALS = 1

GYRO_LSB_DPS = 32767.0 / 2000.0
ACCEL_LSB_G = 32767.0 / 16.0
GYRO_TEMPERATURE_SCALE = 100.0
GYRO_TEMPERATURE_DECIMALS = 2
GYRO_DECIMALS = 2
ACCEL_DECIMALS = 3

ESP_NOW_LAP_TIME_SIZE = 15
ESP_NOW_FREE_TEXT_SIZE = 20

ELRS_STATUS_HEADER_SIZE = 4
ELRS_STATUS_FLAGS = ('connected', 'status1', 'model mismatch', 'armed',
                     'warning1', 'error: connected', 'error: baud rate',
                     'critical warning2')

RepeatedLayout = collections.namedtuple(
    'RepeatedLayout', 'size signed scale decimals unit label')

REPEATED_LAYOUTS = {
    RPM: RepeatedLayout(3, True, 1.0, 0, 'rpm', 'RPM'),
    TEMPERATURE: RepeatedLayout(2, True, TEMPERATURE_SCALE,
                                TEMPERATURE_DECIMALS, '\u00b0C',
                                'Temperature'),
    VOLTAGES: RepeatedLayout(2, False, VOLTAGE_SCALE, VOLTAGE_DECIMALS, 'V',
                             'Voltage'),
}

READERS = {
    (1, False): fields.u8, (1, True): fields.i8,
    (2, False): fields.u16, (2, True): fields.i16,
    (3, False): fields.u24, (3, True): fields.i24,
    (4, False): fields.u32, (4, True): fields.i32,
}

LAYOUTS = {
    GPS_TIME: (9,),
    GPS_EXTENDED: (20,),
    AIRSPEED: (2,),
    HEARTBEAT: (2,),
    BAROMETER: (8,),
    MAGNETOMETER: (6,),
    ACCEL_GYRO: (18,),
    MAVLINK_FC: (9,),
    ESP_NOW: (52,),
}


def hexbyte(value):
    return '0x%02X' % value


def gps_fix_text(index):
    """Return the fix quality of a 0x06 fix type byte."""
    if 0 <= index < len(GPS_FIX_TYPES):
        return GPS_FIX_TYPES[index]
    return 'unknown (%d)' % index


def elrs_flags_text(flags):
    """Return the ELRS status flag byte with the names of the bits it sets."""
    names = [name for bit, name in enumerate(ELRS_STATUS_FLAGS)
             if flags & (1 << bit)]
    if not names:
        names = ['none set']
    return '%s (%s)' % (hexbyte(flags), ', '.join(names))


def source_text(frame_type, source):
    """Return the source id field of one of the repeated reading frames."""
    if frame_type == TEMPERATURE:
        if source == addresses.CRSF_RECEIVER:
            return 'Source id: %d (RX device temperature)' % source
        if source == addresses.CRSF_TRANSMITTER:
            return 'Source id: %d (TX device temperature)' % source
        return 'Source id: %d' % source
    if frame_type == VOLTAGES:
        if source <= VOLTAGE_CELL_SOURCE_MAX:
            return ('Source id: %d (cell voltages of battery %d)'
                    % (source, source + 1))
        return 'Source id: %d (source voltages)' % source
    return 'Source id: %d (motor %d)' % (source, source + 1)


def _fixed_text(data, offset, size):
    """Return a null terminated string of at most ``size`` bytes."""
    chunk = bytes(bytearray(data[offset:offset + size]))
    return fields.text(chunk) or '(empty)'


def _gps_time(data, fitted):
    return [
        Field(0, 2, 'Year: %d' % fields.i16(data, 0)),
        Field(2, 1, 'Month: %d' % fields.u8(data, 2)),
        Field(3, 1, 'Day: %d' % fields.u8(data, 3)),
        Field(4, 3, 'Time: %02d:%02d:%02d' % (fields.u8(data, 4),
                                              fields.u8(data, 5),
                                              fields.u8(data, 6))),
        Field(7, 2, 'Millisecond: %d' % fields.u16(data, 7)),
    ]


def _gps_extended(data, fitted):
    return [
        Field(0, 1, 'Fix: %s' % gps_fix_text(fields.u8(data, 0))),
        Field(1, 2, 'North speed: %s'
              % fields.format_signed(fields.i16(data, 1), 'cm/s')),
        Field(3, 2, 'East speed: %s'
              % fields.format_signed(fields.i16(data, 3), 'cm/s')),
        Field(5, 2, 'Vertical speed: %s'
              % fields.format_signed(fields.i16(data, 5), 'cm/s')),
        Field(7, 2, 'Speed accuracy: %s'
              % fields.format_signed(fields.i16(data, 7), 'cm/s')),
        Field(9, 2, 'Track accuracy: %s'
              % fields.format_decimal(fields.i16(data, 9)
                                      / GPS_TRACK_ACCURACY_SCALE,
                                      1, '\u00b0')),
        Field(11, 2, 'Ellipsoid altitude: %s'
              % fields.format_signed(fields.i16(data, 11), 'm')),
        Field(13, 2, 'Horizontal accuracy: %s'
              % fields.format_signed(fields.i16(data, 13), 'cm')),
        Field(15, 2, 'Vertical accuracy: %s'
              % fields.format_signed(fields.i16(data, 15), 'cm')),
        Field(18, 1, 'HDOP: %s'
              % fields.format_decimal(fields.u8(data, 18) / GPS_DOP_SCALE,
                                      GPS_DOP_DECIMALS)),
        Field(19, 1, 'VDOP: %s'
              % fields.format_decimal(fields.u8(data, 19) / GPS_DOP_SCALE,
                                      GPS_DOP_DECIMALS)),
    ]


def _airspeed(data, fitted):
    return [Field(0, 2, 'Airspeed: %s'
                  % fields.format_decimal(
                      fields.u16(data, 0) / AIRSPEED_SCALE,
                      AIRSPEED_DECIMALS, 'km/h'))]


def _heartbeat(data, fitted):
    origin = fields.u16(data, 0)
    long_name = addresses.describe(origin)[0]
    return [Field(0, 2, 'Origin: %s (%s)' % (long_name, hexbyte(origin)))]


def _barometer(data, fitted):
    return [
        Field(0, 4, 'Pressure: %s'
              % fields.format_signed(fields.i32(data, 0), 'Pa')),
        Field(4, 4, 'Temperature: %s'
              % fields.format_decimal(fields.i32(data, 4)
                                      / BARO_TEMPERATURE_SCALE,
                                      BARO_TEMPERATURE_DECIMALS,
                                      '\u00b0C')),
    ]


def _magnetometer(data, fitted):
    readings = []
    for index, axis in enumerate(('X', 'Y', 'Z')):
        readings.append(Field(index * 2, 2,
                              'Field %s: %s'
                              % (axis, fields.format_decimal(
                                  fields.i16(data, index * 2)
                                  / MAGNETOMETER_SCALE,
                                  MAGNETOMETER_DECIMALS, 'mG'))))
    return readings


def _accel_gyro(data, fitted):
    readings = [Field(0, 4, 'Sample time: %d\u00b5s' % fields.u32(data, 0))]
    for index, axis in enumerate(('X', 'Y', 'Z')):
        offset = 4 + index * 2
        readings.append(Field(offset, 2,
                              'Gyro %s: %s'
                              % (axis, fields.format_decimal(
                                  fields.i16(data, offset) / GYRO_LSB_DPS,
                                  GYRO_DECIMALS, 'dps'))))
    for index, axis in enumerate(('X', 'Y', 'Z')):
        offset = 10 + index * 2
        readings.append(Field(offset, 2,
                              'Accel %s: %s'
                              % (axis, fields.format_decimal(
                                  fields.i16(data, offset) / ACCEL_LSB_G,
                                  ACCEL_DECIMALS, 'g'))))
    readings.append(Field(16, 2, 'Gyro temperature: %s'
                          % fields.format_decimal(
                              fields.i16(data, 16) / GYRO_TEMPERATURE_SCALE,
                              GYRO_TEMPERATURE_DECIMALS, '\u00b0C')))
    return readings


def _mavlink_fc(data, fitted):
    return [
        Field(0, 2, 'Airspeed: %d (raw)' % fields.i16(data, 0)),
        Field(2, 1, 'Base mode flags: %s' % hexbyte(fields.u8(data, 2))),
        Field(3, 4, 'Custom mode: %d' % fields.u32(data, 3)),
        Field(7, 1, 'Autopilot: %d (MAV_AUTOPILOT)' % fields.u8(data, 7)),
        Field(8, 1, 'Vehicle type: %d (MAV_TYPE)' % fields.u8(data, 8)),
    ]


def _esp_now(data, fitted):
    return [
        Field(0, 1, 'Seat position: %d' % fields.u8(data, 0)),
        Field(1, 1, 'Current lap: %d' % fields.u8(data, 1)),
        Field(2, ESP_NOW_LAP_TIME_SIZE,
              'Lap time 1: %s' % _fixed_text(data, 2, ESP_NOW_LAP_TIME_SIZE)),
        Field(2 + ESP_NOW_LAP_TIME_SIZE, ESP_NOW_LAP_TIME_SIZE,
              'Lap time 2: %s'
              % _fixed_text(data, 2 + ESP_NOW_LAP_TIME_SIZE,
                            ESP_NOW_LAP_TIME_SIZE)),
        Field(2 + 2 * ESP_NOW_LAP_TIME_SIZE, ESP_NOW_FREE_TEXT_SIZE,
              'Free text: %s'
              % _fixed_text(data, 2 + 2 * ESP_NOW_LAP_TIME_SIZE,
                            ESP_NOW_FREE_TEXT_SIZE)),
    ]


BUILDERS = {
    GPS_TIME: _gps_time,
    GPS_EXTENDED: _gps_extended,
    AIRSPEED: _airspeed,
    HEARTBEAT: _heartbeat,
    BAROMETER: _barometer,
    MAGNETOMETER: _magnetometer,
    ACCEL_GYRO: _accel_gyro,
    MAVLINK_FC: _mavlink_fc,
    ESP_NOW: _esp_now,
}


def _decode_repeated(frame_type, data):
    data = bytes(bytearray(data))
    layout = REPEATED_LAYOUTS[frame_type]
    label = frame_label(frame_type)
    if not data:
        return [], [(None, ['%s need a source id byte, got 0 payload bytes'
                            % label,
                            'Short %s' % label.lower()])]
    readings = [Field(0, 1, source_text(frame_type, data[0]))]
    values = len(data) - 1
    count = values // layout.size
    read = READERS[(layout.size, layout.signed)]
    for index in range(count):
        offset = 1 + index * layout.size
        readings.append(Field(offset, layout.size,
                              '%s %d: %s'
                              % (layout.label, index + 1,
                                 fields.format_decimal(
                                     read(data, offset) / layout.scale,
                                     layout.decimals, layout.unit))))
    warnings = []
    leftover = values % layout.size
    if leftover:
        warnings.append((None,
                         ['%s has %d undecoded payload byte%s after the '
                          'source id and %d reading%s'
                          % (label, leftover, '' if leftover == 1 else 's',
                             count, '' if count == 1 else 's'),
                          '%d undecoded byte%s'
                          % (leftover, '' if leftover == 1 else 's')]))
    return readings, warnings


def _decode_elrs_status(data):
    data = bytes(bytearray(data))
    label = frame_label(ELRS_STATUS)
    if len(data) < ELRS_STATUS_HEADER_SIZE:
        return [], [(None, ['%s need %d payload bytes, got %d'
                            % (label, ELRS_STATUS_HEADER_SIZE, len(data)),
                            'Short %s' % label.lower()])]
    readings = [
        Field(0, 1, 'Bad packets: %d' % fields.u8(data, 0)),
        Field(1, 2, 'Good packets: %d' % fields.u16(data, 1)),
        Field(3, 1, 'Flags: %s' % elrs_flags_text(fields.u8(data, 3))),
    ]
    message = fields.text(data, ELRS_STATUS_HEADER_SIZE)
    if message:
        readings.append(Field(ELRS_STATUS_HEADER_SIZE,
                              len(data) - ELRS_STATUS_HEADER_SIZE,
                              'Message: %s' % message))
    return readings, []


def decode(frame_type, data):
    """Return ``(fields, warnings)`` for a sensor telemetry payload."""
    if frame_type == ELRS_STATUS:
        return _decode_elrs_status(data)
    if frame_type in REPEATED_LAYOUTS:
        return _decode_repeated(frame_type, data)
    layout = LAYOUTS.get(frame_type)
    if layout is None:
        return [], []
    padded, fitted, warnings = fit_payload(frame_type, data, layout)
    if not fitted:
        return [], warnings
    entries = BUILDERS[frame_type](padded, fitted)
    decoded = [entry for entry in entries
               if entry.offset + entry.size <= fitted]
    return decoded, warnings
