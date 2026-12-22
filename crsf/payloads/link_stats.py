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

"""Link statistics payloads: 0x14, 0x15, 0x1C and 0x1D.

The four types share the link statistics family but not one layout:

- ``0x14`` uplink and downlink: ten bytes, both directions of one link.
- ``0x15`` repeater: a copy of ``0x14`` whose uplink is the repeater to the
  UAV hop, so the same ten fields mean the other direction.
- ``0x1C`` receiver side: five bytes, extended to seven by an antenna 2 RSSI
  and an active antenna byte.
- ``0x1D`` transmitter side: six bytes, extended to eight the same way, and
  carrying a frame rate that ``0x1C`` does not report.

RSSI is a magnitude in ``dBm * -1``, so it is negated here and never printed
as a negative zero. SNR is a signed byte. The RF profile, the TX power and the
antenna are enum indexes: an index the TBS table does not define is labelled
``unknown (n)`` in its own annotation instead of being guessed. It is not an
error, because ELRS modules write their own air rate index
(``expresslrs_RFrates_e``) into the RF profile byte and its order does not
follow the TBS one, so flagging every ELRS frame would be noise.
"""

import collections

from .. import fields
from .. import frames

LINK_STATISTICS = 0x14
LINK_STATISTICS_REPEATER = 0x15
LINK_STATISTICS_RX = 0x1C
LINK_STATISTICS_TX = 0x1D

RF_PROFILES = ('4fps', '50fps', '150fps')
TX_POWER_MW = (0, 10, 25, 100, 500, 1000, 2000, 250, 50)
ANTENNAS = ('1', '2')

LAYOUTS = {
    LINK_STATISTICS: (10,),
    LINK_STATISTICS_REPEATER: (10,),
    LINK_STATISTICS_RX: (5, 7),
    LINK_STATISTICS_TX: (6, 8),
}

Field = collections.namedtuple('Field', 'offset size text')


def rf_profile_text(index):
    """Return the air rate of an RF profile index, or ``unknown (n)``."""
    if index < len(RF_PROFILES):
        return RF_PROFILES[index]
    return 'unknown (%d)' % index


def rf_power_text(index):
    """Return the TX power of an RF power index, or ``unknown (n)``."""
    if index < len(TX_POWER_MW):
        return '%dmW' % TX_POWER_MW[index]
    return 'unknown (%d)' % index


def antenna_text(index):
    """Return the 1-based antenna number of ``index``, or ``unknown (n)``."""
    if index < len(ANTENNAS):
        return ANTENNAS[index]
    return 'unknown (%d)' % index


def _uplink_downlink(data):
    return [
        Field(0, 1, 'Uplink RSSI 1: %s' % fields.format_dbm(-data[0])),
        Field(1, 1, 'Uplink RSSI 2: %s' % fields.format_dbm(-data[1])),
        Field(2, 1, 'Uplink Link Quality: %s'
              % fields.format_percent(data[2])),
        Field(3, 1, 'Uplink SNR: %s'
              % fields.format_signed(fields.signed(data[3], 8), 'dB')),
        Field(4, 1, 'Active Antenna: %s' % antenna_text(data[4])),
        Field(5, 1, 'RF Profile: %s' % rf_profile_text(data[5])),
        Field(6, 1, 'Uplink TX Power: %s' % rf_power_text(data[6])),
        Field(7, 1, 'Downlink RSSI: %s' % fields.format_dbm(-data[7])),
        Field(8, 1, 'Downlink Link Quality: %s'
              % fields.format_percent(data[8])),
        Field(9, 1, 'Downlink SNR: %s'
              % fields.format_signed(fields.signed(data[9], 8), 'dB')),
    ]


def _receiver(data):
    return [
        Field(0, 1, 'Antenna 1 RSSI: %s' % fields.format_dbm(-data[0])),
        Field(1, 1, 'Link RSSI: %s' % fields.format_percent(data[1])),
        Field(2, 1, 'Link Quality: %s' % fields.format_percent(data[2])),
        Field(3, 1, 'SNR: %s'
              % fields.format_signed(fields.signed(data[3], 8), 'dB')),
        Field(4, 1, 'RF Power: %s' % fields.format_dbm(data[4])),
        Field(5, 1, 'Antenna 2 RSSI: %s' % fields.format_dbm(-data[5])),
        Field(6, 1, 'Active Antenna: %s' % antenna_text(data[6])),
    ]


def _transmitter(data):
    return [
        Field(0, 1, 'Antenna 1 RSSI: %s' % fields.format_dbm(-data[0])),
        Field(1, 1, 'Link RSSI: %s' % fields.format_percent(data[1])),
        Field(2, 1, 'Link Quality: %s' % fields.format_percent(data[2])),
        Field(3, 1, 'SNR: %s'
              % fields.format_signed(fields.signed(data[3], 8), 'dB')),
        Field(4, 1, 'RF Power: %s' % fields.format_dbm(data[4])),
        Field(5, 1, 'FPS: %d' % (data[5] * 10)),
        Field(6, 1, 'Antenna 2 RSSI: %s' % fields.format_dbm(-data[6])),
        Field(7, 1, 'Active Antenna: %s' % antenna_text(data[7])),
    ]


BUILDERS = {
    LINK_STATISTICS: _uplink_downlink,
    LINK_STATISTICS_REPEATER: _uplink_downlink,
    LINK_STATISTICS_RX: _receiver,
    LINK_STATISTICS_TX: _transmitter,
}


def label(frame_type):
    """Return the frame name the length warnings are phrased with."""
    spec = frames.get(frame_type)
    if spec is not None and spec.name:
        return spec.name
    return 'Link statistics'


def sizes_text(layout):
    """Return ``10`` or ``5 or 7`` for a layout."""
    sizes = ['%d' % size for size in sorted(layout)]
    if len(sizes) == 1:
        return sizes[0]
    return ', '.join(sizes[:-1]) + ' or ' + sizes[-1]


def _length_warning(frame_type, layout, length, fitted):
    trailing = length - fitted
    return (None, ['%s has %d payload bytes, expected %s '
                   '(+%d trailing byte%s)'
                   % (label(frame_type), length, sizes_text(layout), trailing,
                      '' if trailing == 1 else 's'),
                   '%d payload bytes, %d extra'
                   % (length, trailing)])


def decode(frame_type, data):
    """Return ``(fields, warnings)`` for a link statistics payload.

    ``fields`` is a list of ``Field(offset, size, text)`` covering the bytes
    the layout defines, ``warnings`` a list of ``(offset, texts)`` where an
    offset of ``None`` means the whole payload. A payload shorter than the
    smallest accepted layout decodes nothing; a longer one decodes the largest
    layout it holds and reports the bytes past it.
    """
    layout = LAYOUTS.get(frame_type)
    if layout is None:
        return [], []
    data = bytes(bytearray(data))
    smallest = min(layout)
    if len(data) < smallest:
        return [], [(None, ['%s need %d payload bytes, got %d'
                            % (label(frame_type), smallest, len(data)),
                            'Short %s' % label(frame_type).lower()])]
    length = len(data)
    fitted = max(size for size in layout if size <= length)
    warnings = []
    if length not in layout:
        warnings.append(_length_warning(frame_type, layout, length, fitted))
    missing = max(layout) - length
    padded = data + bytes(bytearray(missing if missing > 0 else 0))
    entries = BUILDERS[frame_type](padded)
    decoded = [entry for entry in entries if entry.offset + entry.size <= fitted]
    return decoded, warnings
