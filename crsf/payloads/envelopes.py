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

"""Passthrough envelopes: 0x34, 0x3A, 0x3C, 0x7A-0x7D, 0x80, 0x88, 0xAA, 0xAC.

These frames carry another protocol inside a CRSF payload: MSP, MAVLink,
Displayport, the ArduPilot and Rotorflight telemetry bridges, KISS and the
CRSF logging and game channels. Decoding the inner protocol is out of scope,
so each one is named by the frame registry, framed and CRC checked by the
decoder, and then annotated as the raw payload it is, with the note that the
inner protocol is not decoded.

Two envelopes carry a documented prefix and are read that far:

- the MSP frames start with a big endian MSP sequence number, which is the
  only part of the payload CRSF itself defines.
- ``0x3A`` starts with a sub-id. ``0x10`` is the handset timing correction a
  radio sends its module: the packet rate in hertz and the offset in tenths of
  a microsecond, both big endian 32 bit. Every other sub-id is reserved, so its
  bytes are shown as they are.

``0x34`` logging is declared with a short header even though its type is above
the extended header threshold; the frame registry records that, so the routing
bytes are not expected here."""

from .. import fields
from . import Field

LOGGING = 0x34
REMOTE = 0x3A
GAME = 0x3C
MSP_REQUEST = 0x7A
MSP_RESPONSE = 0x7B
MSP_WRITE = 0x7C
DISPLAYPORT = 0x7D
ARDUPILOT = 0x80
ROTORFLIGHT = 0x88
MAVLINK = 0xAA
MAVLINK_STATUS = 0xAC

MSP_TYPES = (MSP_REQUEST, MSP_RESPONSE, MSP_WRITE)
MSP_SEQUENCE_SIZE = 2

REMOTE_SUB_ID_SIZE = 1
REMOTE_TIMING = 0x10
REMOTE_TIMING_SIZE = 9
REMOTE_TIMING_OFFSET_SCALE = 10.0

NOT_DECODED = 'inner protocol not decoded'


def hexbytes(data):
    """Return ``data`` as space separated hex bytes."""
    return ' '.join('%02X' % byte for byte in bytearray(data))


def raw_field(label, data, offset=0):
    """Return the raw payload annotation of ``data[offset:]``, if any."""
    payload = bytes(bytearray(data[offset:]))
    if not payload:
        return []
    return [Field(offset, len(payload),
                  '%s (%d bytes): %s (%s)'
                  % (label, len(payload), hexbytes(payload), NOT_DECODED))]


def _msp(data):
    if len(data) < MSP_SEQUENCE_SIZE:
        return raw_field('MSP payload', data)
    return ([Field(0, MSP_SEQUENCE_SIZE, 'MSP sequence: %d'
                   % fields.u16(data, 0))]
            + raw_field('MSP payload', data, MSP_SEQUENCE_SIZE))


def _remote(data):
    if not data:
        return []
    sub_id = data[0]
    if sub_id == REMOTE_TIMING:
        entries = [Field(0, REMOTE_SUB_ID_SIZE,
                         'Sub-id: 0x%02X handset timing correction' % sub_id)]
        if len(data) >= REMOTE_TIMING_SIZE:
            entries.append(Field(1, 4, 'Rate: %dHz' % fields.u32(data, 1)))
            entries.append(Field(5, 4, 'Offset: %s'
                                 % fields.format_decimal(
                                     fields.i32(data, 5)
                                     / REMOTE_TIMING_OFFSET_SCALE,
                                     1, '\u00b5s')))
            entries.extend(raw_field('Payload', data, REMOTE_TIMING_SIZE))
        else:
            entries.extend(raw_field('Payload', data, REMOTE_SUB_ID_SIZE))
        return entries
    entries = [Field(0, REMOTE_SUB_ID_SIZE,
                     'Sub-id: 0x%02X reserved' % sub_id)]
    entries.extend(raw_field('Payload', data, REMOTE_SUB_ID_SIZE))
    return entries


def decode(frame_type, data):
    """Return ``(fields, warnings)`` for a passthrough envelope payload."""
    data = bytes(bytearray(data))
    if frame_type in MSP_TYPES:
        return _msp(data), []
    if frame_type == REMOTE:
        return _remote(data), []
    return raw_field('Log payload' if frame_type == LOGGING else 'Payload',
                     data), []
