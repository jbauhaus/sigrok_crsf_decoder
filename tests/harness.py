"""Drive the crsf decoder the way libsigrokdecode drives a stacked decoder.

A stacked PD never waits on the C side: its parent's ``put()`` calls
``decode(ss, es, data)`` with three arguments. That is exactly what ``run()``
does, so no sigrok installation is needed to exercise the decoder.
"""

import sigrokdecode as srd


def run(decoder_cls, packets, options=None, flush=False):
    """Decode ``packets`` and return ``(decoder, annotations)``.

    ``packets`` is a sequence of ``(startsample, endsample, data)`` tuples as
    the parent decoder would pass them. ``annotations`` is normalised to
    ``[(startsample, endsample, class_id, text)]`` with the longest text of
    each annotation chosen, in emission order. ``flush`` reports a frame that
    is still incomplete, which models the end of a capture: libsigrokdecode
    has no end-of-stream callback of its own.
    """
    decoder = decoder_cls()
    if options is not None:
        decoder.options = dict(options)
    decoder.start()
    for startsample, endsample, data in packets:
        decoder.decode(startsample, endsample, data)
    if flush:
        decoder.flush()
    return decoder, annotations(decoder)


def annotations(decoder):
    """Return the decoder's recorded annotations, in emission order."""
    ann_ids = set()
    for output_id, (output_type, _) in enumerate(getattr(decoder, 'registered_outputs', [])):
        if output_type == srd.OUTPUT_ANN:
            ann_ids.add(output_id)
    result = []
    for startsample, endsample, output_id, data in getattr(decoder, 'puts', []):
        if output_id in ann_ids:
            result.append((startsample, endsample, data[0], longest_text(data[1])))
    return result


def longest_text(texts):
    if isinstance(texts, str):
        return texts
    return max(texts, key=len)


def crc8(data):
    """CRC8/DVB-S2: polynomial 0xD5, init 0x00, no reflection, no final xor."""
    crc = 0
    for byte in bytearray(data):
        crc ^= byte
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0xD5) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc


def frame(addr, ftype, payload=b'', crc=None, dest=None, origin=None,
          extended=None):
    """Build one CRSF frame: address, length, type, [routing], payload, CRC.

    The length byte counts everything after itself, so the CRC is included.
    Extended header frames (type >= 0x28) carry a destination and an origin
    address in front of the payload. ``extended`` overrides that rule for the
    types the specification frames differently, such as the short header
    ``0x34`` logging frame.
    """
    payload = bytes(bytearray(payload))
    if extended is None:
        extended = ftype >= 0x28
    routing = b''
    if extended:
        if dest is None or origin is None:
            raise ValueError('extended header frame 0x%02X needs dest and origin'
                             % ftype)
        routing = bytes(bytearray([dest, origin]))
    body = bytes(bytearray([ftype])) + routing + payload
    if crc is None:
        crc = crc8(body)
    return bytes(bytearray([addr, len(body) + 1])) + body + bytes(bytearray([crc]))


def uart_packets(data, baudrate=115200, samplerate=400000000, data_bits=8,
                 start_sample=0, rxtx=0):
    """Build the uart packet stream for ``data``.

    Mirrors the ``uart`` PD: one ``STARTBIT``, one ``DATA`` and one ``STOPBIT``
    packet per byte, lsb first, with ``DATA`` carrying ``(value, bits)`` where
    each bit is ``[bit, startsample, endsample]``.
    """
    samples_per_bit = float(samplerate) / float(baudrate)
    packets = []
    position = float(start_sample)
    for value in bytearray(data):
        start_bit = sample_span(position, samples_per_bit)
        packets.append((start_bit[0], start_bit[1], ['STARTBIT', rxtx, []]))
        position += samples_per_bit
        bits = []
        for index in range(data_bits):
            span = sample_span(position, samples_per_bit)
            bits.append([(value >> index) & 1, span[0], span[1]])
            position += samples_per_bit
        packets.append((bits[0][1], bits[-1][2],
                        ['DATA', rxtx, [value, bits]]))
        stop_bit = sample_span(position, samples_per_bit)
        packets.append((stop_bit[0], stop_bit[1], ['STOPBIT', rxtx, []]))
        position += samples_per_bit
    return packets


def sample_span(position, samples_per_bit):
    """Turn a float bit boundary into the integer span a decoder sees."""
    startsample = int(round(position))
    endsample = int(round(position + samples_per_bit)) - 1
    return startsample, max(endsample, startsample)
