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

"""Core telemetry payloads: 0x02, 0x07, 0x08, 0x09, 0x1E, 0x21 and 0x23.

The scalings are the ones the TBS CRSF specification gives for each type:

- ``0x02`` GPS: position in degrees from a 1e-7 LSB, groundspeed in km/h from
  a 0.1 km/h LSB, heading in degrees from a 0.01 degree LSB, altitude in
  metres from a -1000 m offset, and a satellite count.
- ``0x07`` variometer: a signed vertical speed in cm/s.
- ``0x08`` battery: voltage in volts from a 0.1 V LSB, current in amperes from
  a 0.1 A LSB, capacity drawn in mAh, remaining charge in percent, and an
  optional trailing sensor id that older senders omit.
- ``0x09`` barometric altitude and vertical speed: the altitude is packed in
  decimetres below MSB set (10000 counts per kilometre of offset) and in
  metres with no offset when MSB is set; the vertical speed is a signed
  centimetre per second count in the four byte form ExpressLRS sends, and a
  logarithmically packed byte in the three byte form of the specification.
- ``0x1E`` attitude: pitch, roll and yaw in degrees from a 100 urad LSB.
- ``0x21`` flight mode: a null terminated string, at most 16 bytes.
- ``0x23`` GPS home: the position and altitude encoding of ``0x02`` without
  the speed, heading and satellite fields.

A value is never printed as a negative zero. An unusable byte count is a
warning, not an exception: the readers of ``fields`` return ``None`` past the
end of a payload and the length rules of the payload package decide how much
of a short frame is decoded."""

import math

from .. import fields
from . import Field, fit_payload, frame_label

GPS = 0x02
VARIO = 0x07
BATTERY = 0x08
BARO_ALTITUDE = 0x09
ATTITUDE = 0x1E
FLIGHT_MODE = 0x21
GPS_HOME = 0x23

POSITION_SCALE = 10000000.0
POSITION_DECIMALS = 7

GROUNDSPEED_SCALE = 10.0
GROUNDSPEED_DECIMALS = 1

HEADING_SCALE = 100.0
HEADING_DECIMALS = 2

ALTITUDE_OFFSET = 1000

BATTERY_VOLTAGE_SCALE = 10.0
BATTERY_CURRENT_SCALE = 10.0

BARO_ALTITUDE_METRE_BIT = 0x8000
BARO_ALTITUDE_METRE_MASK = 0x7FFF
BARO_ALTITUDE_DM_OFFSET = 10000
BARO_ALTITUDE_DM_PER_METRE = 10.0
BARO_ALTITUDE_DECIMALS = 1

VARIO_LINEARITY = 100.0
VARIO_RANGE = 0.026

ATTITUDE_LSB_RAD = 100e-6
ATTITUDE_DECIMALS = 2

FLIGHT_MODE_MAX_BYTES = 16

LAYOUTS = {
    GPS: (15,),
    VARIO: (2,),
    BATTERY: (8, 9),
    BARO_ALTITUDE: (3, 4),
    ATTITUDE: (6,),
    GPS_HOME: (10,),
}


def position_text(value):
    """Return a 1e-7 scaled latitude or longitude in degrees."""
    return fields.format_decimal(value / POSITION_SCALE, POSITION_DECIMALS,
                                 '\u00b0')


def altitude_text(value):
    """Return a metre altitude with the 0x02 sea level offset removed."""
    return fields.format_signed(value - ALTITUDE_OFFSET, 'm')


def baro_altitude_metres(packed):
    """Return the altitude in metres of a packed 0x09 altitude field.

    MSB clear means decimetres below a 10000 count offset, MSB set means
    metres with no offset at all.
    """
    if packed & BARO_ALTITUDE_METRE_BIT:
        return float(packed & BARO_ALTITUDE_METRE_MASK)
    return ((packed - BARO_ALTITUDE_DM_OFFSET)
            / BARO_ALTITUDE_DM_PER_METRE)


def baro_altitude_text(packed):
    """Return the annotation text of a packed 0x09 altitude field."""
    if packed & BARO_ALTITUDE_METRE_BIT:
        return 'Altitude: %dm' % (packed & BARO_ALTITUDE_METRE_MASK)
    return 'Altitude: %s' % fields.format_decimal(
        baro_altitude_metres(packed), BARO_ALTITUDE_DECIMALS, 'm')


def vario_cm_s(packed):
    """Return the cm/s vertical speed of a logarithmically packed 0x09 byte."""
    magnitude = int(round((math.exp(abs(packed) * VARIO_RANGE) - 1.0)
                          * VARIO_LINEARITY))
    return -magnitude if packed < 0 else magnitude


def attitude_degrees(raw):
    """Return degrees of a 0x1E angle whose LSB is 100 urad."""
    return math.degrees(raw * ATTITUDE_LSB_RAD)


def _attitude_text(raw):
    return fields.format_decimal(attitude_degrees(raw), ATTITUDE_DECIMALS,
                                 '\u00b0')


def _gps(data, fitted):
    return [
        Field(0, 4, 'Latitude: %s' % position_text(fields.i32(data, 0))),
        Field(4, 4, 'Longitude: %s' % position_text(fields.i32(data, 4))),
        Field(8, 2, 'Groundspeed: %s'
              % fields.format_decimal(fields.u16(data, 8) / GROUNDSPEED_SCALE,
                                     GROUNDSPEED_DECIMALS, 'km/h')),
        Field(10, 2, 'Heading: %s'
              % fields.format_decimal(fields.u16(data, 10) / HEADING_SCALE,
                                     HEADING_DECIMALS, '\u00b0')),
        Field(12, 2, 'Altitude: %s' % altitude_text(fields.u16(data, 12))),
        Field(14, 1, 'Satellites: %d' % fields.u8(data, 14)),
    ]


def _vario(data, fitted):
    return [Field(0, 2, 'Vertical speed: %s'
                  % fields.format_signed(fields.i16(data, 0), 'cm/s'))]


def _battery(data, fitted):
    volts = fields.u16(data, 0) / BATTERY_VOLTAGE_SCALE
    amps = fields.u16(data, 2) / BATTERY_CURRENT_SCALE
    readings = [
        Field(0, 2, 'Voltage: %s' % fields.format_decimal(volts, 1, 'V')),
        Field(2, 2, 'Current: %s' % fields.format_decimal(amps, 1, 'A')),
        Field(4, 3, 'Capacity used: %dmAh' % fields.u24(data, 4)),
        Field(7, 1, 'Remaining: %d%%' % fields.u8(data, 7)),
    ]
    if fitted > 8:
        readings.append(Field(8, 1, 'Sensor id: %d' % fields.u8(data, 8)))
    return readings


def _baro_altitude(data, fitted):
    readings = [Field(0, 2, baro_altitude_text(fields.u16(data, 0)))]
    if fitted > 3:
        readings.append(Field(2, 2, 'Vertical speed: %s'
                              % fields.format_signed(fields.i16(data, 2),
                                                     'cm/s')))
    else:
        readings.append(Field(2, 1, 'Vertical speed: %s'
                              % fields.format_signed(vario_cm_s(
                                  fields.i8(data, 2)), 'cm/s')))
    return readings


def _attitude(data, fitted):
    return [
        Field(0, 2, 'Pitch: %s' % _attitude_text(fields.i16(data, 0))),
        Field(2, 2, 'Roll: %s' % _attitude_text(fields.i16(data, 2))),
        Field(4, 2, 'Yaw: %s' % _attitude_text(fields.i16(data, 4))),
    ]


def _gps_home(data, fitted):
    return [
        Field(0, 4, 'Latitude: %s' % position_text(fields.i32(data, 0))),
        Field(4, 4, 'Longitude: %s' % position_text(fields.i32(data, 4))),
        Field(8, 2, 'Altitude: %s' % altitude_text(fields.u16(data, 8))),
    ]


BUILDERS = {
    GPS: _gps,
    VARIO: _vario,
    BATTERY: _battery,
    BARO_ALTITUDE: _baro_altitude,
    ATTITUDE: _attitude,
    GPS_HOME: _gps_home,
}


def _decode_flight_mode(data):
    data = bytes(bytearray(data))
    label = frame_label(FLIGHT_MODE)
    if not data:
        return [], [(None, ['%s need 1 payload byte, got 0' % label,
                            'Short %s' % label.lower()])]
    warnings = []
    if len(data) > FLIGHT_MODE_MAX_BYTES:
        warnings.append((None,
                         ['%s has %d payload bytes, expected up to %d'
                          % (label, len(data), FLIGHT_MODE_MAX_BYTES),
                          '%d payload bytes, expected up to %d'
                          % (len(data), FLIGHT_MODE_MAX_BYTES)]))
    mode = fields.text(data)
    if not mode:
        return [Field(0, len(data), 'Flight mode: (empty)')], warnings
    return [Field(0, len(data), 'Flight mode: %s' % mode)], warnings


def decode(frame_type, data):
    """Return ``(fields, warnings)`` for a core telemetry payload.

    The ``0x21`` flight mode is a variable length string and is handled on its
    own; every other type follows the documented sizes of ``LAYOUTS``.
    """
    if frame_type == FLIGHT_MODE:
        return _decode_flight_mode(data)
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
