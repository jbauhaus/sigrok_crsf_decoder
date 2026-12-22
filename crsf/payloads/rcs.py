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

"""Remote control system payloads: 0x29, 0x2B, 0x2C, 0x2D and 0x32.

These are the extended header frames a host and a device use to discover and
configure each other. ``0x28`` is a bare ping: it has no payload and its
target is the destination address, so the decoder annotates it from the
routing bytes and nothing here decodes it.

- ``0x29`` device information: a 32 byte null terminated device name, the
  serial number, the hardware and firmware ids, and the parameter count and
  version.
- ``0x2B`` parameter settings entry: a two byte chunk header in front of the
  entry, whose body starts with the parent folder and the data type and then
  follows the layout of that type.
- ``0x2C`` parameter settings read: the parameter number and the chunk the
  host wants.
- ``0x2D`` parameter value write: the parameter number and the new value
  bytes. The value type is not in the frame, so the decoder uses the type the
  last ``0x2B`` entry of that parameter carried and falls back to the raw
  bytes when there is none.
- ``0x32`` direct command: the command group, the subcommand, the arguments
  of that subcommand, and a command CRC8 with polynomial 0xBA that does not
  replace the frame CRC.

A ``0x2B`` entry larger than one frame arrives split over as many frames as
the device reports, and each of those frames carries the parameter number and
the number of chunks still to come instead of a chunk index. Only the frame
with no chunks left completes the parameter, so the decoder accumulates the
bodies in arrival order and decodes them once at the end.

The information a ``0x2B`` entry gives about a parameter (its name, its
decimal point and its text selection options) is returned as ``ParamInfo`` so
the decoder can remember it per parameter number for ``0x2D``.
"""

import collections

from .. import crc8
from . import Field, fit_payload, frame_label

DEVICE_PING = 0x28
DEVICE_INFO = 0x29
PARAM_ENTRY = 0x2B
PARAM_READ = 0x2C
PARAM_WRITE = 0x2D
DIRECT_COMMAND = 0x32

LAYOUTS = {
    DEVICE_INFO: (46,),
    PARAM_READ: (2,),
}

DEVICE_INFO_NAME_BYTES = 32

HIDDEN_BIT = 0x80
DATA_TYPE_MASK = 0x7F

DATA_UINT8 = 0x00
DATA_INT8 = 0x01
DATA_UINT16 = 0x02
DATA_INT16 = 0x03
DATA_UINT32 = 0x04
DATA_INT32 = 0x05
DATA_UINT64 = 0x06
DATA_INT64 = 0x07
DATA_FLOAT = 0x08
DATA_SELECTION = 0x09
DATA_STRING = 0x0A
DATA_FOLDER = 0x0B
DATA_INFO = 0x0C
DATA_COMMAND = 0x0D
DATA_OUT_OF_RANGE = 0x7F

DATA_TYPES = {
    DATA_UINT8: ('uint8', 1, False),
    DATA_INT8: ('int8', 1, True),
    DATA_UINT16: ('uint16', 2, False),
    DATA_INT16: ('int16', 2, True),
    DATA_UINT32: ('uint32', 4, False),
    DATA_INT32: ('int32', 4, True),
    DATA_UINT64: ('uint64', 8, False),
    DATA_INT64: ('int64', 8, True),
    DATA_FLOAT: ('float', 4, True),
    DATA_SELECTION: ('text selection', 1, False),
    DATA_STRING: ('string', 0, False),
    DATA_FOLDER: ('folder', 0, False),
    DATA_INFO: ('info', 0, False),
    DATA_COMMAND: ('command', 1, False),
    DATA_OUT_OF_RANGE: ('out of range', 0, False),
}

INTEGER_TYPES = (DATA_UINT8, DATA_INT8, DATA_UINT16, DATA_INT16, DATA_UINT32,
                 DATA_INT32, DATA_UINT64, DATA_INT64)

COMMAND_STATUSES = ('ready', 'start', 'progress', 'confirmation needed',
                    'confirm', 'cancel', 'poll')

FOLDER_END = 0xFF

ParamInfo = collections.namedtuple('ParamInfo', 'data_type name decimals options')

Checksum = collections.namedtuple('Checksum', 'offset size ok expected got')


def data_type_text(value):
    """Return the name of a data type byte, without its hidden bit."""
    entry = DATA_TYPES.get(value & DATA_TYPE_MASK)
    if entry is None:
        return 'unknown (0x%02X)' % (value & DATA_TYPE_MASK)
    return entry[0]


def _read_int(data, offset, size, signed=False):
    """Read a big endian integer, or None when it does not fit in ``data``."""
    end = offset + size
    if offset < 0 or end > len(data):
        return None
    return int.from_bytes(bytes(bytearray(data[offset:end])), 'big',
                          signed=signed)


def _read_string(data, offset, limit=None):
    """Return ``(text, size)`` of the null terminated string at ``offset``.

    ``size`` counts the terminator when the payload holds one, so the caller
    can annotate the whole field. An unterminated string runs to the end of
    the payload or to ``limit`` bytes, whichever comes first.
    """
    stop = len(data) if limit is None else min(offset + limit, len(data))
    end = offset
    while end < stop and data[end] != 0:
        end += 1
    value = bytes(bytearray(data[offset:end])).decode('utf-8', 'replace')
    size = end - offset
    if end < stop:
        size += 1
    return value, size


def _hex_bytes(data):
    return ' '.join('%02X' % value for value in bytearray(data))


def _decimals_text(value, decimals):
    """Return a value scaled by ``decimals`` digits, with the raw count."""
    if decimals <= 0:
        return '%d' % value
    scaled = '%.*f' % (decimals, value / float(10 ** decimals))
    if float(scaled) == 0.0:
        scaled = '%.*f' % (decimals, 0.0)
    return '%s (%d)' % (scaled, value)


def _status_text(index):
    if index < len(COMMAND_STATUSES):
        return COMMAND_STATUSES[index]
    return 'unknown (%d)' % index


def _option_text(options, index):
    if options and index < len(options):
        return '%s (%d)' % (options[index], index)
    return '%d' % index


def _device_info(data, fitted):
    name, name_size = _read_string(data, 0, DEVICE_INFO_NAME_BYTES)
    return [
        Field(0, max(name_size, 1), 'Device name: %s' % (name or '(empty)')),
        Field(32, 4, 'Serial number: %d' % _read_int(data, 32, 4)),
        Field(36, 4, 'Hardware id: 0x%08X' % _read_int(data, 36, 4)),
        Field(40, 4, 'Firmware id: 0x%08X' % _read_int(data, 40, 4)),
        Field(44, 1, 'Parameters: %d' % _read_int(data, 44, 1)),
        Field(45, 1, 'Parameter version: %d' % _read_int(data, 45, 1)),
    ]


def _param_read(data, fitted):
    return [
        Field(0, 1, 'Param number: %d' % _read_int(data, 0, 1)),
        Field(1, 1, 'Chunk: %d' % _read_int(data, 1, 1)),
    ]


BUILDERS = {
    DEVICE_INFO: _device_info,
    PARAM_READ: _param_read,
}


def decode(frame_type, data):
    """Return ``(fields, warnings)`` for a fixed layout extended payload."""
    layout = LAYOUTS.get(frame_type)
    if layout is None:
        return [], []
    padded, fitted, warnings = fit_payload(frame_type, data, layout)
    if not fitted:
        return [], warnings
    entries = BUILDERS[frame_type](padded, fitted)
    decoded = [entry for entry in entries if entry.offset + entry.size <= fitted]
    return decoded, warnings


def split_chunk(data):
    """Return ``(parameter number, chunks remaining, body)`` of a 0x2B frame.

    The body is the entry itself, without the two byte chunk header, and may
    hold only the first part of a parameter that is longer than one frame.
    """
    data = bytes(bytearray(data))
    if len(data) < 2:
        return None, 0, data
    return data[0], data[1], data[2:]


def _entry_float(data, offset):
    value = _read_int(data, offset, 4, True)
    minimum = _read_int(data, offset + 4, 4, True)
    maximum = _read_int(data, offset + 8, 4, True)
    default = _read_int(data, offset + 12, 4, True)
    decimals = _read_int(data, offset + 16, 1) or 0
    step = _read_int(data, offset + 17, 4, True)
    unit, unit_size = _read_string(data, offset + 21)
    entries = []
    for label, reading, at in (('Value', value, offset),
                               ('Min', minimum, offset + 4),
                               ('Max', maximum, offset + 8),
                               ('Default', default, offset + 12)):
        if reading is not None:
            entries.append(Field(at, 4, '%s: %s'
                                 % (label, _decimals_text(reading, decimals))))
    if step is not None:
        entries.append(Field(offset + 17, 4, 'Step: %s'
                             % _decimals_text(step, decimals)))
    if unit:
        entries.append(Field(offset + 21, unit_size, 'Unit: %s' % unit))
    return entries, [], decimals, ()


def _entry_selection(data, offset):
    options_text, options_size = _read_string(data, offset)
    offset += options_size
    options = tuple(option for option in options_text.split(';') if option)
    entries = []
    if options_text:
        entries.append(Field(offset - options_size, options_size,
                             'Options: %s' % options_text))
    for label in ('Value', 'Min', 'Max', 'Default'):
        value = _read_int(data, offset, 1)
        if value is not None:
            entries.append(Field(offset, 1, '%s: %s'
                                 % (label, _option_text(options, value))))
        offset += 1
    unit, unit_size = _read_string(data, offset)
    if unit:
        entries.append(Field(offset, unit_size, 'Unit: %s' % unit))
    return entries, [], 0, options


def _entry_string(data, offset):
    value, value_size = _read_string(data, offset)
    entries = [Field(offset, max(value_size, 1),
                     'Value: %s' % (value or '(empty)'))]
    offset += value_size
    length = _read_int(data, offset, 1)
    if length is not None:
        entries.append(Field(offset, 1, 'Max length: %d' % length))
    return entries, [], 0, ()


def _entry_folder(data, offset):
    children = []
    start = offset
    while offset < len(data) and data[offset] != FOLDER_END:
        children.append(data[offset])
        offset += 1
    if offset < len(data):
        offset += 1
    text = ', '.join('%d' % child for child in children) or '(none)'
    entries = [Field(start, max(offset - start, 1), 'Children: %s' % text)]
    return entries, [], 0, ()


def _entry_info(data, offset):
    info, size = _read_string(data, offset)
    entries = [Field(offset, max(size, 1), 'Info: %s' % (info or '(empty)'))]
    return entries, [], 0, ()


def _entry_command(data, offset):
    status = _read_int(data, offset, 1)
    timeout = _read_int(data, offset + 1, 1)
    info, size = _read_string(data, offset + 2)
    entries = []
    if status is not None:
        entries.append(Field(offset, 1, 'Status: %s' % _status_text(status)))
    if timeout is not None:
        entries.append(Field(offset + 1, 1, 'Timeout: %dms' % (timeout * 100)))
    if size:
        entries.append(Field(offset + 2, size, 'Info: %s'
                             % (info or '(empty)')))
    return entries, [], 0, ()


def _entry_integer(data, offset, data_type):
    _, size, signed = DATA_TYPES[data_type]
    entries = []
    for label in ('Value', 'Min', 'Max', 'Default'):
        value = _read_int(data, offset, size, signed)
        if value is not None:
            entries.append(Field(offset, size, '%s: %d' % (label, value)))
        offset += size
    unit, unit_size = _read_string(data, offset)
    if unit:
        entries.append(Field(offset, unit_size, 'Unit: %s' % unit))
    return entries, [], 0, ()


def _integer_builder(data_type):
    def build(data, offset):
        return _entry_integer(data, offset, data_type)
    return build


ENTRY_BUILDERS = {
    DATA_FLOAT: _entry_float,
    DATA_SELECTION: _entry_selection,
    DATA_STRING: _entry_string,
    DATA_FOLDER: _entry_folder,
    DATA_INFO: _entry_info,
    DATA_COMMAND: _entry_command,
}

for _data_type in INTEGER_TYPES:
    ENTRY_BUILDERS[_data_type] = _integer_builder(_data_type)


def decode_entry(number, body):
    """Return ``(fields, warnings, info)`` for one assembled 0x2B body.

    ``body`` starts at the parent folder byte and runs to the end of the
    parameter, with the chunk header already removed. ``info`` is the
    ``ParamInfo`` the decoder keeps for later ``0x2D`` writes, or None when
    the body is too short to name a type.
    """
    data = bytes(bytearray(body))
    if len(data) < 2:
        label = '%s for parameter %d' % (frame_label(PARAM_ENTRY), number)
        return [], [(None, ['%s needs 2 payload bytes after its chunk header, '
                            'got %d' % (label, len(data)),
                            'Short parameter entry'])], None
    parent = data[0]
    raw_type = data[1]
    data_type = raw_type & DATA_TYPE_MASK
    name, name_size = _read_string(data, 2)
    entries = [
        Field(0, 1, 'Parent folder: %d' % parent),
        Field(1, 1, 'Type: %s%s' % (data_type_text(data_type),
                                    ' (hidden)' if raw_type & HIDDEN_BIT
                                    else '')),
    ]
    if name_size:
        entries.append(Field(2, name_size, 'Name: %s' % (name or '(empty)')))
    offset = 2 + name_size
    builder = ENTRY_BUILDERS.get(data_type)
    if builder is None:
        if offset < len(data):
            entries.append(Field(offset, len(data) - offset, 'Data: %s'
                                 % _hex_bytes(data[offset:])))
        decimals, options = 0, ()
    else:
        more, _, decimals, options = builder(data, offset)
        entries.extend(more)
    info = ParamInfo(data_type, name, decimals, options)
    return entries, [], info


def decode_write(data, info=None):
    """Return ``(fields, warnings)`` for a 0x2D parameter write.

    ``info`` is the ``ParamInfo`` of the parameter number the decoder saw in
    a ``0x2B`` entry, and decides how the value bytes are read. Without it,
    and for a type a write has no reading for, the bytes are shown as hex.
    """
    data = bytes(bytearray(data))
    if not data:
        return [], [(None, ['%s needs a parameter number, got 0 payload bytes'
                            % frame_label(PARAM_WRITE), 'Short parameter write'])]
    number = data[0]
    value = data[1:]
    label = 'Param %d' % number
    if info is not None and info.name:
        label += ' (%s)' % info.name
    entries = [Field(0, 1, label)]
    entries.extend(_write_value(value, info))
    return entries, []


def _write_value(value, info):
    if not value:
        return []
    data_type = info.data_type if info is not None else None
    if data_type == DATA_FLOAT and len(value) >= 4:
        decimals = info.decimals or 0
        return [Field(0, 4, 'Value: %s'
                      % _decimals_text(_read_int(value, 0, 4, True),
                                       decimals))]
    if data_type in INTEGER_TYPES:
        _, size, signed = DATA_TYPES[data_type]
        if len(value) >= size:
            return [Field(0, size, 'Value: %d'
                          % _read_int(value, 0, size, signed))]
    if data_type == DATA_SELECTION:
        return [Field(0, 1, 'Value: %s'
                      % _option_text(info.options, value[0]))]
    if data_type == DATA_STRING:
        text, size = _read_string(value, 0)
        return [Field(0, max(size, 1), 'Value: %s' % (text or '(empty)'))]
    if data_type == DATA_COMMAND:
        return [Field(0, 1, 'Status: %s' % _status_text(value[0]))]
    return [Field(0, len(value), 'Value: %s' % _hex_bytes(value))]


COMMAND_ACK = 0xFF

COMMAND_GROUPS = {
    COMMAND_ACK: ('Command ACK', {}),
    0x01: ('Flight controller', {0x01: 'Force disarm',
                                 0x02: 'Scale channel'}),
    0x03: ('Bluetooth', {0x01: 'Reset', 0x02: 'Enable', 0x64: 'Echo'}),
    0x05: ('OSD', {0x01: 'Send buttons'}),
    0x08: ('VTX', {0x01: 'Change channel (discontinued)',
                   0x02: 'Set frequency',
                   0x03: 'Change power (discontinued)',
                   0x04: 'Enable pit mode on power up',
                   0x05: 'Power up from pit mode',
                   0x06: 'Set dynamic power',
                   0x08: 'Set power'}),
    0x09: ('LED', {}),
    0x0A: ('General', {0x70: 'Protocol speed proposal',
                       0x71: 'Protocol speed proposal response'}),
    0x10: ('Crossfire', {0x01: 'Set receiver in bind mode',
                         0x02: 'Cancel bind mode',
                         0x03: 'Set bind id',
                         0x05: 'Model selection',
                         0x06: 'Current model selection',
                         0x07: 'Reply current model selection',
                         0x0A: 'Enable RX telemetry',
                         0x0B: 'Disable RX telemetry',
                         0x0C: 'Factory reset',
                         0x0D: 'Reset to factory firmware'}),
    0x13: ('RC over WiFi', {0x01: 'Enable', 0x02: 'Disable'}),
    0x20: ('Flow control', {0x01: 'Subscribe', 0x02: 'Unsubscribe'}),
    0x22: ('Screen', {0x01: 'Pop-up message start',
                      0x02: 'Selection return value'}),
}

ARGUMENT_SIZES = {'u8': 1, 'u16': 2, 'u32': 4}

COMMAND_ARGUMENTS = {
    (0x03, 0x02): (('u8', 'Enable'),),
    (0x05, 0x01): (('u8', 'Buttons'),),
    (0x08, 0x02): (('u16', 'Frequency', 'MHz'),),
    (0x08, 0x04): (('u8', 'Pit mode'),),
    (0x08, 0x06): (('u8', 'Power', 'dBm'),),
    (0x08, 0x08): (('u8', 'Power', 'dBm'),),
    (0x0A, 0x70): (('u8', 'Port'), ('u32', 'Baudrate')),
    (0x0A, 0x71): (('u8', 'Port'), ('u8', 'Accepted')),
    (0x10, 0x05): (('u8', 'Model number'),),
    (0x10, 0x07): (('u8', 'Model number'),),
    (0x20, 0x01): (('u8', 'Frame type'), ('u16', 'Max interval', 'ms')),
    (0x20, 0x02): (('u8', 'Frame type'),),
    (0x22, 0x02): (('u8', 'Value'), ('u8', 'Response')),
}

ACK_ACTIONS = {
    0x00: 'not executed (unknown command or no function yet)',
    0x01: 'target already took action',
}


def decode_command(data, prefix=b''):
    """Return ``(fields, warnings, checksums)`` for a 0x32 direct command.

    ``prefix`` is the frame type and the two routing bytes, which the command
    CRC covers in front of the command id and its payload. The checksums are
    ``Checksum`` entries the decoder reports on its own checksum row, since a
    command carries a second CRC inside the payload of an already checked
    frame.
    """
    data = bytes(bytearray(data))
    if len(data) < 2:
        return [], [(None, ['%s needs a command id and a command CRC, got %d '
                            'payload bytes' % (frame_label(DIRECT_COMMAND),
                                               len(data)),
                            'Short command'])], []
    expected = crc8.command_crc8(bytes(bytearray(prefix)) + data[:-1])
    checksums = [Checksum(len(data) - 1, 1, expected == data[-1], expected,
                          data[-1])]
    group = data[0]
    group_name, subcommands = COMMAND_GROUPS.get(group, (None, {}))
    if group_name is None:
        entries = [Field(0, 1, 'Command: unknown (0x%02X)' % group)]
        rest = data[1:-1]
        if rest:
            entries.append(Field(1, len(rest), 'Data: %s'
                                 % _hex_bytes(rest)))
        return entries, [], checksums
    entries = [Field(0, 1, 'Command: %s (0x%02X)' % (group_name, group))]
    if group == COMMAND_ACK:
        entries.append(Field(1, 1, 'ACK for command: 0x%02X' % data[1]))
        _ack_arguments(data, entries)
        return entries, [], checksums
    subcommand = data[1]
    sub_name = subcommands.get(subcommand)
    if sub_name is None:
        entries.append(Field(1, 1, 'Subcommand: unknown (0x%02X)'
                             % subcommand))
    else:
        entries.append(Field(1, 1, 'Subcommand: %s (0x%02X)'
                             % (sub_name, subcommand)))
    _command_arguments(data, entries, (group, subcommand))
    return entries, [], checksums


def _ack_arguments(data, entries):
    offset = 2
    action = _read_int(data, offset, 1)
    if action is None:
        return
    entries.append(Field(offset, 1, 'Action: %s'
                         % ACK_ACTIONS.get(action, 'unknown (%d)' % action)))
    info, size = _read_string(data, offset + 1,
                              len(data) - 1 - (offset + 1))
    if size:
        entries.append(Field(offset + 1, size, 'Info: %s'
                             % (info or '(empty)')))


def _command_arguments(data, entries, key):
    offset = 2
    for argument in COMMAND_ARGUMENTS.get(key, ()):
        size = ARGUMENT_SIZES[argument[0]]
        if offset + size > len(data) - 1:
            break
        unit = argument[2] if len(argument) > 2 else ''
        entries.append(Field(offset, size, '%s: %d%s'
                             % (argument[1], _read_int(data, offset, size),
                                unit)))
        offset += size
    _trailing_text(data, entries, offset)


def _trailing_text(data, entries, offset):
    """Annotate whatever the arguments did not cover, text first."""
    end = len(data) - 1
    if offset >= end:
        return
    text, size = _read_string(data, offset, end - offset)
    if text:
        entries.append(Field(offset, size, 'Text: %s' % text))
        offset += size
    if offset < end:
        entries.append(Field(offset, end - offset, 'Data: %s'
                             % _hex_bytes(data[offset:end])))
