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

"""CRSF device addresses, as listed in the CRSF specification.

Every address is a legal sync byte, so this table also decides where a frame
may start. The long name is used in detailed annotations, the short one in
the concise form.
"""

BROADCAST = 0x00
NAT_FIRST = 0x20
NAT_LAST = 0x7F
CRSF_RECEIVER = 0xEC
CRSF_TRANSMITTER = 0xEE

ADDRESSES = {
    0x00: ('all devices', 'Broadcast'),
    0x0E: ('Cloud', 'Cloud'),
    0x10: ('USB device', 'USB'),
    0x12: ('Bluetooth/WiFi module', 'BT/WiFi'),
    0x13: ('WiFi receiver', 'WiFi RX'),
    0x14: ('Video receiver', 'VRX'),
    0x80: ('OSD', 'OSD'),
    0x8A: ('reserved address', 'reserved'),
    0xB0: ('Crossfire reserved address', 'reserved'),
    0xB2: ('Crossfire reserved address', 'reserved'),
    0xC0: ('voltage/current sensor', 'CURR'),
    0xC2: ('GPS', 'GPS'),
    0xC4: ('TBS Blackbox', 'BBOX'),
    0xC8: ('Flight controller', 'FC'),
    0xCA: ('reserved address', 'reserved'),
    0xCC: ('Race tag', 'RACE'),
    0xCE: ('VTX', 'VTX'),
    0xEA: ('remote control', 'HS'),
    0xEB: ('Repeater receiver', 'RPT RX'),
    0xEC: ('CRSF receiver', 'RX'),
    0xED: ('Repeater transmitter module', 'RPT TX'),
    0xEE: ('CRSF transmitter module', 'TX'),
    0xEF: ('ExpressLRS Lua', 'LUA'),
    0xF0: ('reserved address', 'reserved'),
    0xF2: ('reserved address', 'reserved'),
}

ADDRESSES.update({0x90 + index: ('ESC %d' % (index + 1), 'ESC%d' % (index + 1))
                  for index in range(8)})


def is_address(value):
    """Return whether ``value`` can be the sync byte of a frame."""
    return value in ADDRESSES or NAT_FIRST <= value <= NAT_LAST


def describe(value):
    """Return ``(long_name, short_name)`` for an address or sync byte."""
    entry = ADDRESSES.get(value)
    if entry is not None:
        return entry
    if NAT_FIRST <= value <= NAT_LAST:
        return 'NAT dynamic address', 'NAT'
    return 'unknown address', 'unknown'
