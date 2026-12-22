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

"""Typed readers for CRSF payload bytes and unit formatters.

CRSF is big endian for every multi-byte field. All readers tolerate short
payloads: they return ``None`` when the requested bytes are not present, so a
payload decoder can report a warning instead of raising. ``format_signed``
never prints a negative zero, which the old link statistics output did.
"""


def _value(data, offset, size, signed):
    end = offset + size
    if offset < 0 or end > len(data):
        return None
    value = int.from_bytes(bytes(bytearray(data[offset:end])), 'big', signed=signed)
    return value


def u8(data, offset=0):
    return _value(data, offset, 1, False)


def i8(data, offset=0):
    return _value(data, offset, 1, True)


def u16(data, offset=0):
    return _value(data, offset, 2, False)


def i16(data, offset=0):
    return _value(data, offset, 2, True)


def u24(data, offset=0):
    return _value(data, offset, 3, False)


def i24(data, offset=0):
    return _value(data, offset, 3, True)


def u32(data, offset=0):
    return _value(data, offset, 4, False)


def i32(data, offset=0):
    return _value(data, offset, 4, True)


def signed(value, bits=8):
    """Reinterpret an unsigned ``bits``-wide ``value`` as signed."""
    sign_bit = 1 << (bits - 1)
    if value & sign_bit:
        return value - (1 << bits)
    return value


def text(data, offset=0, encoding='utf-8'):
    """Return the zero terminated string starting at ``offset``."""
    if offset >= len(data):
        return ''
    end = offset
    while end < len(data) and data[end] != 0:
        end += 1
    return bytes(bytearray(data[offset:end])).decode(encoding, 'replace')


def format_signed(value, unit=''):
    """Format an integer with an optional unit, never as negative zero."""
    if value < 0:
        return '-%d%s' % (-value, unit)
    return '%d%s' % (value, unit)


def format_decimal(value, decimals, unit=''):
    """Format a scaled value with fixed decimals, never as negative zero."""
    text = '%.*f' % (decimals, value)
    if float(text) == 0.0:
        text = '%.*f' % (decimals, 0.0)
    return text + unit


def format_dbm(value):
    return format_signed(value, 'dBm')


def format_percent(value):
    return format_signed(value, '%')


def format_speed(value):
    return format_signed(value, 'm/s')


def format_cm(value):
    return format_signed(value, 'cm')


def format_deg(value):
    return format_signed(value, '\u00b0')


def format_us(value):
    return format_signed(value, '\u00b5s')
