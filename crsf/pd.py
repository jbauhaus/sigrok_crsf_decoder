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

import sigrokdecode as srd

from . import addresses
from . import crc8
from . import frames
from .payloads import envelopes
from .payloads import link_stats
from .payloads import rc_channels
from .payloads import rcs
from .payloads import sensors
from .payloads import telemetry

ANN_FRAME = 0
ANN_ADDRESS = 1
ANN_TYPE = 2
ANN_LENGTH = 3
ANN_ROUTE = 4
ANN_FIELD = 5
ANN_CHECKSUM = 6
ANN_WARNING = 7
ANN_ERROR = 8
ANN_DIRECTION = 9

DIRECTION_LABELS = {0: ('RX', 'uart rx channel'), 1: ('TX', 'uart tx channel')}

VALIDATE_CRC_DEFAULT = 'yes'
PAYLOAD_BYTES_DEFAULT = 'no'
RXTX_LABELS_DEFAULT = 'yes'


class State(object):
    SYNC, LENGTH, TYPE, PAYLOAD = range(4)


def hexbyte(value):
    return '0x%02X' % value


def bits_span(bits, fallback):
    if not bits:
        return fallback
    return min(bit[1] for bit in bits), max(bit[2] for bit in bits)


def address_text(value):
    long_name, short_name = addresses.describe(value)
    return ['To %s (%s)' % (long_name, hexbyte(value)), 'To %s' % short_name]


class Decoder(srd.Decoder):
    api_version = 3
    id = 'crsf'
    name = "CRSF"
    longname = "Crossfire rc protocol"
    desc = 'A protocol for radio control systems.'
    license = 'gplv2+'
    inputs = ['uart']
    outputs = ['crsf']
    tags = ['radio', 'control', 'RC']
    annotations = (
        ('frame', 'Whole frame'),
        ('address', 'Device address'),
        ('type', 'Frame type'),
        ('length', 'Frame length'),
        ('route', 'Routing'),
        ('field', 'Payload field'),
        ('checksum', 'Checksum'),
        ('warning', 'Warning'),
        ('error', 'Error'),
        ('direction', 'Frame direction'),
    )
    annotation_rows = (
        ('frame', 'Frame', (ANN_FRAME, ANN_ADDRESS, ANN_TYPE, ANN_LENGTH,
                            ANN_ROUTE, ANN_DIRECTION)),
        ('payload', 'Payload', (ANN_FIELD,)),
        ('checksum', 'Checksum', (ANN_CHECKSUM,)),
        ('errors', 'Errors', (ANN_WARNING, ANN_ERROR)),
    )
    options = (
        {'id': 'validate_crc', 'desc': 'Verify the CRC8 of every frame',
         'default': VALIDATE_CRC_DEFAULT,
         'values': (VALIDATE_CRC_DEFAULT, 'no')},
        {'id': 'field_units', 'desc': 'RC channel units',
         'default': rc_channels.UNITS_BOTH,
         'values': (rc_channels.UNITS_BOTH, rc_channels.UNITS_RAW,
                    rc_channels.UNITS_ENGINEERING)},
        {'id': 'channel_index_base', 'desc': 'Number of the first RC channel',
         'default': 1, 'values': (1, 0)},
        {'id': 'payload_bytes', 'desc': 'Annotate the raw payload bytes',
         'default': PAYLOAD_BYTES_DEFAULT,
         'values': (PAYLOAD_BYTES_DEFAULT, 'yes')},
        {'id': 'rxtx_labels', 'desc': 'Annotate the frame direction',
         'default': RXTX_LABELS_DEFAULT,
         'values': (RXTX_LABELS_DEFAULT, 'no')},
    )

    def __init__(self):
        self._reset_frame()
        self._reset_state()

    def reset(self):
        self._reset_frame()
        self._reset_state()

    def start(self):
        self.out_ann = self.register(srd.OUTPUT_ANN)
        self.out_proto = self.register(srd.OUTPUT_PYTHON)

    def _reset_frame(self):
        self.state = State.SYNC
        self.address = None
        self.address_span = None
        self.length = 0
        self.length_span = None
        self.frame_type = None
        self.type_span = None
        self.spec = None
        self.extended = False
        self.body = []
        self.frame_start = None
        self.last_span = None
        self.destination = None
        self.destination_span = None
        self.origin = None
        self.rxtx = None

    def _reset_state(self):
        self.param_chunks = {}
        self.param_info = {}

    def decode(self, ss, es, data):
        ptype, rxtx, pdata = data

        # For now, ignore all UART packets except the actual data packets.
        if ptype != 'DATA':
            return
        bits = pdata[1]
        self.rxtx = rxtx
        self._byte(pdata[0] & 0xFF, bits_span(bits, (ss, es)), bits)

    def flush(self):
        """Report a frame that is still incomplete when the byte stream ends.

        libsigrokdecode has no end-of-stream callback, so a real session never
        calls this; the test harness uses it to model the end of a capture.
        """
        if self.state == State.SYNC or self.frame_start is None:
            return
        end = self.last_span[1] if self.last_span else self.frame_start
        received = (1 if self.frame_type is not None else 0) + len(self.body)
        self.put(self.frame_start, end, self.out_ann,
                 [ANN_WARNING,
                  ['Truncated frame: %s %d of %d bytes received'
                   % (hexbyte(self.address), received, self.length),
                   'Truncated frame']])
        self._reset_frame()

    def _byte(self, value, span, bits):
        self.last_span = span
        while True:
            if self.state == State.SYNC:
                if addresses.is_address(value):
                    self._begin_frame(value, span)
                else:
                    self.put(span[0], span[1], self.out_ann,
                             [ANN_ERROR, ['Junk byte %s' % hexbyte(value),
                                          'Junk %s' % hexbyte(value)]])
                return
            if self.state == State.LENGTH:
                if frames.FRAME_LENGTH_MIN <= value <= frames.FRAME_LENGTH_MAX:
                    self.length = value
                    self.length_span = span
                    self.state = State.TYPE
                    return
                self.put(span[0], span[1], self.out_ann,
                         [ANN_WARNING, ['Invalid frame length %d' % value,
                                        'Invalid length %d' % value]])
                self._reset_frame()
                continue
            if self.state == State.TYPE:
                self._begin_type(value, span)
                return
            self.body.append((value, span, bits))
            if len(self.body) >= self.length - 1:
                self._end_frame()
            return

    def _begin_frame(self, value, span):
        self.address = value
        self.address_span = span
        self.frame_start = span[0]
        self.state = State.LENGTH
        self.put(span[0], span[1], self.out_ann, [ANN_ADDRESS, address_text(value)])
        self._emit_direction(span)

    def _begin_type(self, value, span):
        self.frame_type = value
        self.type_span = span
        self.spec = frames.get(value)
        self.extended = frames.is_extended(value)
        self.body = []
        self.state = State.PAYLOAD
        self._emit_length()
        if self.spec is not None:
            self.put(span[0], span[1], self.out_ann,
                     [ANN_TYPE, ['%s (%s)' % (self.spec.name, hexbyte(value)),
                                 '%s (%s)' % (self.spec.abbrev, hexbyte(value))]])

    def _payload_size(self):
        routing = 2 if self.extended else 0
        return max(self.length - 2 - routing, 0)

    def _emit_length(self):
        if self.extended and self.length < 4:
            self.put(self.length_span[0], self.length_span[1], self.out_ann,
                     [ANN_WARNING,
                      ['Extended frame length %d is too short for the routing bytes'
                       % self.length, 'Length %d too short' % self.length]])
        layout = 'type+routing+payload+crc' if self.extended else 'type+payload+crc'
        self.put(self.length_span[0], self.length_span[1], self.out_ann,
                 [ANN_LENGTH, ['len %d (%s), payload %d'
                               % (self.length, layout, self._payload_size()),
                               'len %d' % self.length]])

    def _end_frame(self):
        body = self.body
        frame_end = body[-1][1][1]
        if self.extended:
            if len(body) < 3:
                self.put(self.frame_start, frame_end, self.out_ann,
                         [ANN_WARNING,
                          ['Truncated extended frame with %d byte(s) after the type'
                           % len(body), 'Truncated frame']])
                self._reset_frame()
                return
            destination = body[0]
            origin = body[1]
            payload = body[2:-1]
            checksum = body[-1]
        else:
            destination = None
            origin = None
            payload = body[:-1]
            checksum = body[-1]

        if destination is not None:
            self.destination = destination[0]
            self.destination_span = destination[1]
            self.origin = origin[0]

        if self._validate_crc():
            expected = crc8.crc8(self._crc_bytes(body))
            crc_ok = expected == checksum[0]
        else:
            expected = None
            crc_ok = None
        if self.extended:
            self._emit_route(destination, origin)
        self._emit_checksum(checksum, expected, crc_ok)
        self._emit_frame(frame_end, crc_ok)
        self._emit_payload(payload, frame_end)
        self._emit_payload_bytes(payload)
        self._emit_record(frame_end, payload, crc_ok)
        self._reset_frame()

    def _crc_bytes(self, body):
        return bytes(bytearray([self.frame_type] + [entry[0] for entry in body[:-1]]))

    def _emit_route(self, destination, origin):
        dest_long, dest_short = addresses.describe(destination[0])
        origin_long, origin_short = addresses.describe(origin[0])
        self.put(destination[1][0], origin[1][1], self.out_ann,
                 [ANN_ROUTE,
                  ['dest %s (%s), origin %s (%s)'
                   % (dest_long, hexbyte(destination[0]),
                      origin_long, hexbyte(origin[0])),
                   'dest %s, origin %s' % (dest_short, origin_short)]])

    def _emit_checksum(self, checksum, expected, ok):
        if ok is None:
            texts = ['CRC not validated (%s)' % hexbyte(checksum[0]),
                     'CRC not validated']
            class_id = ANN_CHECKSUM
        elif ok:
            texts = ['CRC ok (%s)' % hexbyte(expected), 'CRC ok']
            class_id = ANN_CHECKSUM
        else:
            texts = ['CRC error (expected %s, got %s)'
                     % (hexbyte(expected), hexbyte(checksum[0])), 'CRC error']
            class_id = ANN_ERROR
        self.put(checksum[1][0], checksum[1][1], self.out_ann, [class_id, texts])

    def _emit_frame(self, frame_end, ok):
        if self.spec is None:
            return
        text = '%s %d bytes %s %s' % (hexbyte(self.address), self.length,
                                      hexbyte(self.frame_type), self.spec.abbrev)
        if ok is False:
            text += ', CRC error'
        self.put(self.frame_start, frame_end, self.out_ann,
                 [ANN_FRAME, [text, '%s %d bytes' % (hexbyte(self.address), self.length)]])

    def _emit_direction(self, span):
        if not self._rxtx_labels():
            return
        label = DIRECTION_LABELS.get(self.rxtx)
        if label is None:
            return
        self.put(span[0], span[1], self.out_ann,
                 [ANN_DIRECTION, ['Direction: %s (%s)' % label, label[0]]])

    def _emit_payload_bytes(self, payload):
        if not self._payload_bytes():
            return
        for index, entry in enumerate(payload):
            span = entry[1]
            self.put(span[0], span[1], self.out_ann,
                     [ANN_FIELD, ['Payload +%d: %s' % (index, hexbyte(entry[0])),
                                  '+%d %s' % (index, hexbyte(entry[0]))]])

    def _emit_record(self, frame_end, payload, crc_ok):
        record = frames.Frame(
            type=self.frame_type,
            address=self.address,
            destination=self.destination,
            origin=self.origin,
            payload=bytes(bytearray(entry[0] for entry in payload)),
            crc_ok=crc_ok)
        self.put(self.frame_start, frame_end, self.out_proto, record)

    def _emit_payload(self, payload, frame_end):
        spec = self.spec
        if spec is None:
            self.put(self.frame_start, frame_end, self.out_ann,
                     [ANN_WARNING,
                      ['Type %s (unknown, %d payload bytes)'
                       % (hexbyte(self.frame_type), len(payload)),
                       'Type %s unknown' % hexbyte(self.frame_type)]])
            return
        if spec.recognised_only or not spec.handler:
            span = self._payload_span(payload)
            self.put(span[0], span[1], self.out_ann,
                     [ANN_FIELD,
                      ['%s payload not decoded (%d bytes)'
                       % (spec.name, len(payload)), 'Payload not decoded']])
            return
        handler = getattr(self, 'decode_' + spec.handler, None)
        if handler is None:
            self.put(self.frame_start, frame_end, self.out_ann,
                     [ANN_WARNING, ['No payload decoder for %s' % hexbyte(self.frame_type),
                                    'No decoder']])
            return
        handler(payload)

    def _payload_span(self, payload):
        if payload:
            return payload[0][1][0], payload[-1][1][1]
        return self.type_span

    def _option(self, name, default):
        """Return the value of one option.

        libsigrokdecode replaces the ``options`` tuple of the class with a
        dict of the selected values, the defaults included, on the instance
        before the decoder runs, so that dict is what a decoder reads. A
        decoder that was never handed one, as when it is driven directly
        rather than through a session, falls back to the default below.
        """
        values = getattr(self, 'options', None)
        if isinstance(values, dict):
            value = values.get(name)
            if value is not None:
                return value
        return default

    def _flag(self, name, default):
        """Return a yes/no option as a bool.

        The value comes back as the string of the option list a user picks
        from, but a decoder driven directly may have set a bool, an int or
        ``None`` instead, so every spelling of yes and no is accepted.
        """
        value = self._option(name, default)
        if isinstance(value, str):
            return value.strip().lower() not in ('no', 'false', 'off', '0', '')
        return bool(value)

    def _validate_crc(self):
        return self._flag('validate_crc', VALIDATE_CRC_DEFAULT)

    def _payload_bytes(self):
        return self._flag('payload_bytes', PAYLOAD_BYTES_DEFAULT)

    def _rxtx_labels(self):
        return self._flag('rxtx_labels', RXTX_LABELS_DEFAULT)

    def _channel_units(self):
        units = self._option('field_units', rc_channels.UNITS_BOTH)
        if units not in rc_channels.UNIT_CHOICES:
            return rc_channels.UNITS_BOTH
        return units

    def _channel_index_base(self):
        try:
            return int(self._option('channel_index_base', 1))
        except (TypeError, ValueError):
            return 1

    def _channel_data_bits(self, payload, skip=0):
        """Return the narrowest UART data width in the payload, in bits."""
        entries = payload[skip:]
        if not entries:
            return 8
        return min(len(entry[2]) for entry in entries)

    def _warn_narrow_uart(self, payload, label, available):
        span = self._payload_span(payload)
        self.put(span[0], span[1], self.out_ann,
                 [ANN_WARNING,
                  ['%s need 8 uart data bits, got %d' % (label, available),
                   'Narrow uart data bits']])

    def _channel_bits(self, payload, skip=0):
        """Return one ``[value, ss, es]`` entry per channel bit of ``payload``.

        Only the eight bits that carry the byte value are used, so the channel
        boundaries are the same whatever the ``uart`` data width above eight.
        """
        bits = []
        for entry in payload[skip:]:
            bits.extend(entry[2][:8])
        return bits

    def _emit_channels(self, bits, resolution, convert, starting_channel):
        base = self._channel_index_base()
        units = self._channel_units()
        values = [bit[0] for bit in bits]
        channels = rc_channels.unpack_channels(values, resolution)
        for index, (value, first, last) in enumerate(
                channels[:rc_channels.CHANNEL_COUNT]):
            number = starting_channel + index + base
            self.put(bits[first][1], bits[last][2], self.out_ann,
                     [ANN_FIELD, rc_channels.channel_texts(
                         number, value, convert(value), units)])

    def _decode_packed_channels(self, payload, convert, label):
        needed = rc_channels.CHANNEL_COUNT * rc_channels.CHANNEL_BITS_11
        needed_bytes = (needed + 7) // 8
        if len(payload) < needed_bytes:
            span = self._payload_span(payload)
            self.put(span[0], span[1], self.out_ann,
                     [ANN_WARNING,
                      ['%s need %d payload bytes, got %d'
                       % (label, needed_bytes, len(payload)),
                       'Short RC payload']])
            return
        available = self._channel_data_bits(payload)
        if available < 8:
            self._warn_narrow_uart(payload, label, available)
            return
        bits = self._channel_bits(payload)[:needed]
        self._emit_channels(bits, rc_channels.CHANNEL_BITS_11, convert, 0)

    def decode_rc_channels_packed(self, payload):
        self._decode_packed_channels(payload, rc_channels.ticks_to_us,
                                     'RC channels')

    def decode_rc_channels_packed_11b(self, payload):
        self._decode_packed_channels(
            payload,
            lambda ticks: rc_channels.subset_ticks_to_us(
                ticks, rc_channels.CHANNEL_BITS_11),
            'RC channels (deprecated 11 bit layout)')

    def decode_rc_channels_subset(self, payload):
        if not payload:
            span = self._payload_span(payload)
            self.put(span[0], span[1], self.out_ann,
                     [ANN_WARNING,
                      ['RC subset channels need a configuration byte, got 0 '
                       'payload bytes', 'Short RC subset payload']])
            return
        starting_channel, resolution, digital_switch = rc_channels.subset_config(
            payload[0][0])
        self.put(payload[0][1][0], payload[0][1][1], self.out_ann,
                 [ANN_FIELD, rc_channels.subset_config_texts(
                     starting_channel, resolution, digital_switch)])
        available = self._channel_data_bits(payload, 1)
        if available < 8:
            self._warn_narrow_uart(payload, 'RC subset channels', available)
            return
        bits = self._channel_bits(payload, 1)
        if len(bits) < resolution:
            span = self._payload_span(payload)
            self.put(span[0], span[1], self.out_ann,
                     [ANN_WARNING,
                      ['RC subset channels need at least %d payload bits after '
                       'the configuration byte, got %d'
                       % (resolution, len(bits)),
                       'Short RC subset payload']])
            return
        self._emit_channels(
            bits, resolution,
            lambda ticks: rc_channels.subset_ticks_to_us(ticks, resolution),
            starting_channel)
        leftover = len(bits) % resolution
        if leftover:
            span = self._payload_span(payload)
            self.put(span[0], span[1], self.out_ann,
                     [ANN_WARNING,
                      ['RC subset payload has %d undecoded bit(s) after %d bit '
                       'channels' % (leftover, resolution),
                       '%d undecoded bits' % leftover]])

    def _decode_payload(self, module, frame_type, payload):
        data = bytes(bytearray(entry[0] for entry in payload))
        entries, warnings = module.decode(frame_type, data)
        spans = [entry[1] for entry in payload]
        self._emit_fields(entries, spans)
        self._emit_warnings(warnings, spans, self._payload_span(payload))

    def _emit_fields(self, entries, spans):
        for entry in entries:
            if entry.offset >= len(spans):
                continue
            last = min(entry.offset + entry.size, len(spans)) - 1
            self.put(spans[entry.offset][0], spans[last][1], self.out_ann,
                     [ANN_FIELD, [entry.text]])

    def _emit_warnings(self, warnings, spans, fallback):
        for offset, texts in warnings:
            if offset is None or offset >= len(spans):
                span = fallback
            else:
                span = spans[offset]
            self.put(span[0], span[1], self.out_ann, [ANN_WARNING, texts])

    def _emit_checksums(self, checksums, spans):
        for entry in checksums:
            if entry.offset >= len(spans):
                continue
            last = min(entry.offset + entry.size, len(spans)) - 1
            if entry.ok:
                texts = ['Command CRC ok (%s)' % hexbyte(entry.expected),
                         'Command CRC ok']
                class_id = ANN_CHECKSUM
            else:
                texts = ['Command CRC error (expected %s, got %s)'
                         % (hexbyte(entry.expected), hexbyte(entry.got)),
                         'Command CRC error']
                class_id = ANN_ERROR
            self.put(spans[entry.offset][0], spans[last][1], self.out_ann,
                     [class_id, texts])

    def _span_of(self, spans, fallback):
        """Return the span covering every entry of ``spans``."""
        if not spans:
            return fallback
        return spans[0][0], spans[-1][1]

    def _decode_link_stats(self, frame_type, payload):
        self._decode_payload(link_stats, frame_type, payload)

    def decode_link_statistics(self, payload):
        self._decode_link_stats(link_stats.LINK_STATISTICS, payload)

    def decode_link_statistics_repeater(self, payload):
        self._decode_link_stats(link_stats.LINK_STATISTICS_REPEATER, payload)

    def decode_link_statistics_rx(self, payload):
        self._decode_link_stats(link_stats.LINK_STATISTICS_RX, payload)

    def decode_link_statistics_tx(self, payload):
        self._decode_link_stats(link_stats.LINK_STATISTICS_TX, payload)

    def decode_telemetry(self, payload):
        self._decode_payload(telemetry, self.frame_type, payload)

    def decode_sensors(self, payload):
        self._decode_payload(sensors, self.frame_type, payload)

    def decode_elrs_status(self, payload):
        self._decode_payload(sensors, sensors.ELRS_STATUS, payload)

    def decode_envelope(self, payload):
        self._decode_payload(envelopes, self.frame_type, payload)

    def decode_device_ping(self, payload):
        if self.destination is None:
            return
        long_name, short_name = addresses.describe(self.destination)
        self.put(self.destination_span[0], self.destination_span[1],
                 self.out_ann,
                 [ANN_FIELD,
                  ['Ping target: %s (%s)' % (long_name,
                                             hexbyte(self.destination)),
                   'Ping %s' % short_name]])

    def decode_device_info(self, payload):
        self._decode_payload(rcs, rcs.DEVICE_INFO, payload)

    def decode_param_read(self, payload):
        self._decode_payload(rcs, rcs.PARAM_READ, payload)

    def decode_param_entry(self, payload):
        data = bytes(bytearray(entry[0] for entry in payload))
        spans = [entry[1] for entry in payload]
        number, remaining, body = rcs.split_chunk(data)
        if number is None:
            whole = self._payload_span(payload)
            self.put(whole[0], whole[1], self.out_ann,
                     [ANN_WARNING,
                      ['Parameter entry needs 2 payload bytes for its chunk '
                       'header, got %d' % len(data), 'Short parameter entry']])
            return
        if remaining:
            plural = '' if remaining == 1 else 's'
            texts = ['Param %d: %d chunk%s remaining'
                     % (number, remaining, plural),
                     'Param %d: %d left' % (number, remaining)]
        else:
            texts = ['Param %d: last chunk' % number, 'Param %d: last' % number]
        self.put(spans[0][0], spans[1][1], self.out_ann, [ANN_FIELD, texts])
        pending = self.param_chunks.setdefault(number, {'data': [], 'spans': []})
        pending['data'].extend(body)
        pending['spans'].extend(spans[2:])
        if remaining:
            return
        del self.param_chunks[number]
        assembled = bytes(bytearray(pending['data']))
        entries, warnings, info = rcs.decode_entry(number, assembled)
        self._emit_fields(entries, pending['spans'])
        self._emit_warnings(warnings, pending['spans'],
                            self._span_of(pending['spans'],
                                          self._payload_span(payload)))
        if info is not None:
            self.param_info[number] = info

    def decode_param_write(self, payload):
        data = bytes(bytearray(entry[0] for entry in payload))
        spans = [entry[1] for entry in payload]
        info = self.param_info.get(data[0]) if data else None
        entries, warnings = rcs.decode_write(data, info)
        self._emit_fields(entries, spans)
        self._emit_warnings(warnings, spans, self._payload_span(payload))

    def decode_direct_command(self, payload):
        data = bytes(bytearray(entry[0] for entry in payload))
        spans = [entry[1] for entry in payload]
        destination = self.destination if self.destination is not None else 0
        origin = self.origin if self.origin is not None else 0
        prefix = bytes(bytearray([self.frame_type, destination, origin]))
        entries, warnings, checksums = rcs.decode_command(data, prefix)
        self._emit_fields(entries, spans)
        self._emit_checksums(checksums, spans)
        self._emit_warnings(warnings, spans, self._payload_span(payload))
