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

"""RC channel payloads: 0x16, 0x17 and 0x18.

The channel values are packed as an unsigned little-endian bit stream, so the
boundaries between channels fall inside bytes. Everything here is a pure
function over bytes or over a list of bits, which keeps the decoder free of
bit twiddling and lets the tests compare against an independent packer.

Conversions are the ones in the TBS CRSF specification:

- ``0x16``: ``us = (ticks - 992) * 5 / 8 + 1500``, 16 channels of 11 bit.
- ``0x17``: ``us = ticks * scale + 988`` with a scale of 1.0, 0.5, 0.25 or
  0.125 for 10, 11, 12 and 13 bit channels.
- ``0x18``: the 0x16 layout with the 0x17 conversion, unused in practice.
"""

CHANNEL_COUNT = 16
CHANNEL_BITS_11 = 11

CHANNEL_TICKS_CENTER = 992
CHANNEL_TICKS_MIN = 172
CHANNEL_TICKS_MAX = 1811
CHANNEL_TICKS_UNREACHABLE = 0

UNITS_RAW = 'raw'
UNITS_BOTH = 'both'
UNITS_ENGINEERING = 'engineering'
UNIT_CHOICES = (UNITS_RAW, UNITS_BOTH, UNITS_ENGINEERING)

SUBSET_STARTING_CHANNEL_BITS = 5
SUBSET_DIGITAL_SWITCH_BIT = 7
SUBSET_RESOLUTIONS = (10, 11, 12, 13)


def byte_bits(data):
    """Expand bytes into their bits, least significant bit first."""
    bits = []
    for value in bytearray(data):
        for offset in range(8):
            bits.append((value >> offset) & 1)
    return bits


def unpack_channels(bits, resolution):
    """Return ``[(value, first_bit, last_bit)]`` for every whole channel.

    ``bits`` is one entry per bit, in wire order; a trailing partial channel
    is left out rather than decoded from missing bits.
    """
    channels = []
    if resolution < 1:
        return channels
    for index in range(len(bits) // resolution):
        first = index * resolution
        value = 0
        for offset in range(resolution):
            value |= (bits[first + offset] & 1) << offset
        channels.append((value, first, first + resolution - 1))
    return channels


def unpack_11bit_channels(data):
    """Return the channel values of a 0x16 style payload of ``data``."""
    channels = unpack_channels(byte_bits(data), CHANNEL_BITS_11)
    return [value for value, _, _ in channels[:CHANNEL_COUNT]]


def subset_scale(resolution):
    """Return the microsecond scale of a 0x17 channel of ``resolution`` bits."""
    return 2.0 ** (10 - resolution)


def ticks_to_us(ticks):
    """Convert a 0x16 channel value to microseconds."""
    return (ticks - CHANNEL_TICKS_CENTER) * 5.0 / 8.0 + 1500.0


def subset_ticks_to_us(ticks, resolution):
    """Convert a 0x17 channel value of ``resolution`` bits to microseconds."""
    return ticks * subset_scale(resolution) + 988.0


US_MIN = ticks_to_us(CHANNEL_TICKS_MIN)
US_MAX = ticks_to_us(CHANNEL_TICKS_MAX)


def channel_flags(ticks, us):
    """Return the out-of-range flags of a channel, as a tuple of text.

    The rails are the pulse widths of the 11 bit values 172 and 1811, so a
    channel packed at another resolution is judged on the same scale.
    """
    if ticks == CHANNEL_TICKS_UNREACHABLE:
        return ('unreachable',)
    if us < US_MIN:
        return ('below min',)
    if us == US_MAX:
        return ('at max',)
    if us > US_MAX:
        return ('above max',)
    return ()


def channel_texts(number, ticks, us, units=UNITS_BOTH):
    """Return the annotation texts of one channel.

    ``number`` is the channel number the decoder reports, ``ticks`` the raw
    value from the payload and ``us`` its converted pulse width, rounded half
    up to a whole microsecond. ``units`` selects raw ticks, microseconds, or
    both.
    """
    label = 'Ch %d' % number
    micro = '%dus' % int(us + 0.5)
    raw = '%d' % ticks
    if units == UNITS_RAW:
        value, brief = raw, raw
    elif units == UNITS_ENGINEERING:
        value = brief = micro
    else:
        value, brief = '%s (%s)' % (micro, raw), raw
    flags = channel_flags(ticks, us)
    if flags:
        note = ', '.join(flags)
        value = '%s [%s]' % (value, note)
        brief = '%s [%s]' % (brief, note)
    return ['%s: %s' % (label, value), '%s %s' % (label, brief)]


def subset_config(value):
    """Split a 0x17 configuration byte into starting channel, bits and flag."""
    starting_channel = value & 0x1F
    resolution_index = (value >> SUBSET_STARTING_CHANNEL_BITS) & 0x03
    digital_switch = bool(value & (1 << SUBSET_DIGITAL_SWITCH_BIT))
    return starting_channel, SUBSET_RESOLUTIONS[resolution_index], digital_switch


def subset_config_texts(starting_channel, resolution, digital_switch):
    """Return the annotation texts of a 0x17 configuration byte."""
    flag = 'set' if digital_switch else 'clear'
    return ['Start channel %d, %d bit resolution, digital switch %s'
            % (starting_channel, resolution, flag),
            'start %d, %d bit, dsw %s'
            % (starting_channel, resolution, flag)]
