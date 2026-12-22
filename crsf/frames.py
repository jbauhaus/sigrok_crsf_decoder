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

"""Frame type registry.

``FRAMES`` is the single source of truth for frame dispatch, annotation names
and the documented payload sizes. A type that is listed but has no payload
decoder yet is marked ``recognised_only``; its framing is still annotated.
"""

import collections

HEADER_BROADCAST = 'broadcast'
HEADER_EXTENDED = 'extended'

FRAME_LENGTH_MIN = 2
FRAME_LENGTH_MAX = 62

EXTENDED_HEADER_FIRST_TYPE = 0x28

FrameSpec = collections.namedtuple(
    'FrameSpec',
    'frame_type name abbrev header payload_sizes handler phase summary '
    'recognised_only',
)
FrameSpec.__new__.__defaults__ = ('', 0, '', False)


def is_extended(frame_type):
    """Return whether ``frame_type`` uses the extended header layout."""
    return frame_type >= EXTENDED_HEADER_FIRST_TYPE


def get(frame_type):
    """Return the ``FrameSpec`` for ``frame_type``, or None if unlisted."""
    return FRAMES.get(frame_type)


FRAMES = {}


def _add(spec):
    FRAMES[spec.frame_type] = spec


_add(FrameSpec(0x02, 'GPS', 'GPS', HEADER_BROADCAST, (15,), 'telemetry', 4,
               'latitude, longitude, groundspeed, heading, altitude, '
               'satellites'))
_add(FrameSpec(0x03, 'GPS time', 'GPS time', HEADER_BROADCAST, (9,), '', 6,
               'year, month, day, hour, minute, second, millisecond', True))
_add(FrameSpec(0x06, 'GPS extended', 'GPS ext', HEADER_BROADCAST, (20,), '', 6,
               'fix type, speed and accuracy, ellipsoid altitude, DOP', True))
_add(FrameSpec(0x07, 'Variometer sensor', 'Vario', HEADER_BROADCAST, (2,),
               'telemetry', 4, 'vertical speed'))
_add(FrameSpec(0x08, 'Battery sensor', 'Battery', HEADER_BROADCAST, (8, 9),
               'telemetry', 4,
               'voltage, current, capacity used, remaining, sensor id'))
_add(FrameSpec(0x09, 'Barometric altitude and vertical speed', 'Baro alt',
               HEADER_BROADCAST, (3, 4), 'telemetry', 4,
               'packed altitude, vertical speed'))
_add(FrameSpec(0x0A, 'Airspeed', 'Airspeed', HEADER_BROADCAST, (2,), '', 6,
               'airspeed', True))
_add(FrameSpec(0x0B, 'Heartbeat', 'Heartbeat', HEADER_BROADCAST, (2,), '', 6,
               'origin address', True))
_add(FrameSpec(0x0C, 'RPM', 'RPM', HEADER_BROADCAST, (), '', 6,
               'source id and one or more RPM values', True))
_add(FrameSpec(0x0D, 'Temperature', 'Temp', HEADER_BROADCAST, (), '', 6,
               'source id and one or more temperatures', True))
_add(FrameSpec(0x0E, 'Voltages', 'Voltages', HEADER_BROADCAST, (), '', 6,
               'source id and one or more cell voltages', True))
_add(FrameSpec(0x0F, 'Discontinued', 'disc.', HEADER_BROADCAST, (), '', 6,
               'discontinued frame type', True))
_add(FrameSpec(0x10, 'VTX telemetry or OpenTX sync', 'VTX/OpenTX',
               HEADER_BROADCAST, (5, 10), '', 6,
               'VTX power, frequency and pit mode, or sync timings', True))
_add(FrameSpec(0x11, 'Barometer', 'Baro', HEADER_BROADCAST, (8,), '', 6,
               'pressure, temperature', True))
_add(FrameSpec(0x12, 'Magnetometer', 'Mag', HEADER_BROADCAST, (6,), '', 6,
               'field strength X, Y, Z', True))
_add(FrameSpec(0x13, 'Accelerometer and gyroscope', 'Accel/gyro',
               HEADER_BROADCAST, (18,), '', 6,
               'sample time, gyro, accel, gyro temperature', True))
_add(FrameSpec(0x14, 'Link statistics', 'Link stats', HEADER_BROADCAST, (10,),
               'link_statistics', 3,
               'uplink and downlink RSSI, LQ, SNR, antenna, RF mode, TX power'))
_add(FrameSpec(0x15, 'Link statistics repeater', 'Link stats rpt',
               HEADER_BROADCAST, (10,), 'link_statistics_repeater', 3,
               'repeater link statistics: uplink is the repeater to UAV hop'))
_add(FrameSpec(0x16, 'RC channels packed', 'RC chan', HEADER_BROADCAST, (22,),
               'rc_channels_packed', 2,
               '16 channels of 11 bit each, little endian'))
_add(FrameSpec(0x17, 'Subset RC channels packed', 'RC subset',
               HEADER_BROADCAST, (), 'rc_channels_subset', 2,
               'starting channel, 10 to 13 bit resolution and a digital '
               'switch flag in the first payload byte'))
_add(FrameSpec(0x18, 'RC channels packed 11 bit', 'RC chan 11b',
               HEADER_BROADCAST, (22,), 'rc_channels_packed_11b', 2,
               'deprecated 16 channel layout using the subset conversion'))
_add(FrameSpec(0x1C, 'Link statistics RX', 'Link RX', HEADER_BROADCAST,
               (5, 7), 'link_statistics_rx', 3,
               'receiver side link statistics, 5 bytes or 7 with antenna 2'))
_add(FrameSpec(0x1D, 'Link statistics TX', 'Link TX', HEADER_BROADCAST,
               (6, 8), 'link_statistics_tx', 3,
               'transmitter side link statistics, 6 bytes or 8 with antenna 2'))
_add(FrameSpec(0x1E, 'Attitude', 'Attitude', HEADER_BROADCAST, (6,),
               'telemetry', 4, 'pitch, roll, yaw'))
_add(FrameSpec(0x1F, 'MAVLink flight controller', 'MAVLink FC',
               HEADER_BROADCAST, (9,), '', 6,
               'airspeed, base mode, custom mode, autopilot, firmware', True))
_add(FrameSpec(0x21, 'Flight mode', 'Flight mode', HEADER_BROADCAST, (),
               'telemetry', 4, 'flight mode string'))
_add(FrameSpec(0x22, 'ESP_NOW race messages', 'ESP_NOW', HEADER_BROADCAST,
               (52,), '', 6, 'seat position, lap, lap times, free text', True))
_add(FrameSpec(0x23, 'GPS home', 'GPS home', HEADER_BROADCAST, (10,),
               'telemetry', 4, 'latitude, longitude, altitude'))
_add(FrameSpec(0x27, 'Reserved', 'reserved', HEADER_BROADCAST, (), '', 6,
               'reserved frame type', True))

_add(FrameSpec(0x28, 'Device ping', 'Device ping', HEADER_EXTENDED, (0,),
               'device_ping', 5, 'target address in the destination byte'))
_add(FrameSpec(0x29, 'Device info', 'Device info', HEADER_EXTENDED, (46,),
               'device_info', 5,
               'device name, serial, hardware and firmware id, parameter '
               'counts'))
_add(FrameSpec(0x2B, 'Parameter settings entry', 'Param entry',
               HEADER_EXTENDED, (), 'param_entry', 5,
               'parameter number, chunks remaining, data type, value'))
_add(FrameSpec(0x2C, 'Parameter settings read', 'Param read',
               HEADER_EXTENDED, (2,), 'param_read', 5,
               'parameter number, chunk'))
_add(FrameSpec(0x2D, 'Parameter value write', 'Param write', HEADER_EXTENDED,
               (), 'param_write', 5, 'parameter number, value bytes'))
_add(FrameSpec(0x2E, 'ELRS status', 'ELRS status', HEADER_EXTENDED, (), '', 6,
               'vendor extension: good and bad packet counts, flags', True))
_add(FrameSpec(0x32, 'Direct command', 'Command', HEADER_EXTENDED, (),
               'direct_command', 5,
               'command id, subcommand, arguments and command CRC'))
_add(FrameSpec(0x34, 'Logging', 'Logging', HEADER_EXTENDED, (), '', 6,
               'raw logging payload', True))
_add(FrameSpec(0x3A, 'Remote related', 'Remote', HEADER_EXTENDED, (), '', 6,
               'remote control extension frames', True))
_add(FrameSpec(0x3C, 'Game', 'Game', HEADER_EXTENDED, (), '', 6,
               'raw game payload', True))
_add(FrameSpec(0x7A, 'MSP request', 'MSP req', HEADER_EXTENDED, (6,), '', 6,
               'MSP sequence and payload', True))
_add(FrameSpec(0x7B, 'MSP response', 'MSP resp', HEADER_EXTENDED, (56,), '', 6,
               'MSP sequence and payload', True))
_add(FrameSpec(0x7C, 'MSP write', 'MSP write', HEADER_EXTENDED, (6,), '', 6,
               'MSP sequence and payload', True))
_add(FrameSpec(0x7D, 'Displayport command', 'Displayport', HEADER_EXTENDED, (),
               '', 6, 'raw displayport payload', True))
_add(FrameSpec(0x80, 'ArduPilot passthrough', 'ArduPilot', HEADER_EXTENDED, (),
               '', 6, 'raw passthrough payload', True))
_add(FrameSpec(0x88, 'Rotorflight telemetry envelope', 'Rotorflight',
               HEADER_EXTENDED, (), '', 6, 'raw telemetry payload', True))
_add(FrameSpec(0xAA, 'MAVLink envelope', 'MAVLink', HEADER_EXTENDED, (), '', 6,
               'raw MAVLink payload', True))
_add(FrameSpec(0xAC, 'MAVLink system status sensor', 'MAVLink status',
               HEADER_EXTENDED, (), '', 6, 'raw MAVLink payload', True))
