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

"""Payload decoders, one module per frame family.

Every family exposes the same interface: ``decode(frame_type, data)`` returns
``(fields, warnings)``, where ``fields`` is a list of ``Field(offset, size,
text)`` covering the payload bytes of one decoded reading and ``warnings`` a
list of ``(offset, texts)`` with an offset of ``None`` for the whole payload.
The decoder maps each offset back to that byte's sample span, so a payload
module never has to know about sample numbers.

The length rules are shared, because they are the same for every family: the
payload sizes a type documents are a set, the largest one that fits is
decoded, and a payload that is shorter than the smallest one decodes nothing.
A payload longer than the largest one keeps its readings and reports the extra
bytes, because the specification says a receiver must ignore fields it does
not know rather than reject the frame.
"""

import collections

from .. import frames

Field = collections.namedtuple('Field', 'offset size text')


def frame_label(frame_type):
    """Return the frame name the length warnings are phrased with."""
    spec = frames.get(frame_type)
    if spec is not None and spec.name:
        return spec.name
    return 'Frame 0x%02X' % frame_type


def sizes_text(layout):
    """Return ``10`` or ``5 or 7`` for a layout of payload sizes."""
    sizes = ['%d' % size for size in sorted(layout)]
    if len(sizes) == 1:
        return sizes[0]
    return ', '.join(sizes[:-1]) + ' or ' + sizes[-1]


def fit_payload(frame_type, data, layout):
    """Return ``(padded, fitted, warnings)`` for a payload of ``layout``.

    ``padded`` is the payload extended to the largest documented size so a
    builder can read every field it describes, ``fitted`` the largest
    documented size the payload actually holds (0 when it is too short), and
    ``warnings`` the length complaints, if any.
    """
    data = bytes(bytearray(data))
    label = frame_label(frame_type)
    smallest = min(layout)
    if len(data) < smallest:
        return data, 0, [(None, ['%s need %d payload bytes, got %d'
                                 % (label, smallest, len(data)),
                                 'Short %s' % label.lower()])]
    length = len(data)
    fitted = max(size for size in layout if size <= length)
    warnings = []
    if length not in layout:
        trailing = length - fitted
        warnings.append((None,
                         ['%s has %d payload bytes, expected %s '
                          '(+%d trailing byte%s)'
                          % (label, length, sizes_text(layout), trailing,
                             '' if trailing == 1 else 's'),
                          '%d payload bytes, %d extra'
                          % (length, trailing)]))
    missing = max(layout) - length
    padded = data + bytes(bytearray(missing if missing > 0 else 0))
    return padded, fitted, warnings
