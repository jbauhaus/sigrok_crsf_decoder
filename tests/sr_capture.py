"""Read a sigrok session bundle (.sr) and recover the UART bytes it holds.

An ``.sr`` file is a zip archive with a ``metadata`` text file and one raw
sample file per capture file. Reading it needs nothing but the standard
library, which is what makes the two committed captures usable as regression
tests when libsigrokdecode is not installed.
"""

import zipfile
from pathlib import Path

from harness import sample_span

SI_PREFIXES = (('GHz', 1000000000), ('MHz', 1000000), ('kHz', 1000), ('Hz', 1))


class SampledByte:
    """One UART character recovered from a logic capture."""

    def __init__(self, value, bits, start_bit, stop_bit, stop_sample):
        self.value = value
        self.bits = bits
        self.start_bit = start_bit
        self.stop_bit = stop_bit
        self.stop_sample = stop_sample

    @property
    def startsample(self):
        return self.start_bit[0]

    @property
    def endsample(self):
        return self.stop_bit[1]

    def packets(self, rxtx=0):
        """Return this character's uart packet triple."""
        return [
            (self.start_bit[0], self.start_bit[1], ['STARTBIT', rxtx, []]),
            (self.bits[0][1], self.bits[-1][2], ['DATA', rxtx, [self.value, self.bits]]),
            (self.stop_bit[0], self.stop_bit[1], ['STOPBIT', rxtx, []]),
        ]

    def __repr__(self):
        return 'SampledByte(value=0x%02X, startsample=%d)' % (self.value, self.startsample)


class Capture:
    def __init__(self, path, samplerate, unitsize, probe_count, data):
        self.path = path
        self.samplerate = samplerate
        self.unitsize = unitsize
        self.probe_count = probe_count
        self.data = data
        self._probe_bits = {}

    def __len__(self):
        return len(self.data) // self.unitsize

    def probe_bits(self, probe=0):
        """Return one byte per sample, 0 or 1, for ``probe``."""
        if not 0 <= probe < self.probe_count:
            raise ValueError('probe %d is not one of this capture\'s %d probes'
                             % (probe, self.probe_count))
        cached = self._probe_bits.get(probe)
        if cached is None:
            cached = _extract_bits(self.data, self.unitsize, probe)
            self._probe_bits[probe] = cached
        return cached


def load(path):
    path = Path(path)
    with zipfile.ZipFile(str(path)) as bundle:
        members = bundle.namelist()
        metadata = parse_metadata(bundle.read('metadata').decode('utf-8', 'replace'))
        device = metadata.get('device 1', {})
        capturefile = device.get('capturefile', 'logic-1')
        member = capturefile + '-1'
        if member not in members:
            candidates = [name for name in members if name.startswith(capturefile)]
            if not candidates:
                raise ValueError('%s holds no %s sample file' % (path, capturefile))
            member = candidates[0]
        data = bundle.read(member)
    samplerate = parse_samplerate(device['samplerate'])
    unitsize = int(device.get('unitsize', 1))
    probe_count = int(device.get('total probes', 1))
    if unitsize < 1 or len(data) % unitsize:
        raise ValueError('%s: %d bytes is not a whole number of %d-byte samples'
                         % (path, len(data), unitsize))
    return Capture(path, samplerate, unitsize, probe_count, data)


def parse_metadata(text):
    """Parse the ``[global]``/``[device 1]`` sections into a dict of dicts."""
    sections = {}
    current = sections.setdefault('', {})
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith('[') and line.endswith(']'):
            current = sections.setdefault(line[1:-1].strip(), {})
            continue
        key, _, value = line.partition('=')
        current[key.strip()] = value.strip()
    return sections


def parse_samplerate(text):
    """Parse ``400 MHz``, ``20kHz`` or ``115200`` into samples per second."""
    text = text.strip()
    for suffix, multiplier in SI_PREFIXES:
        if text.endswith(suffix):
            return int(round(float(text[:-len(suffix)].strip()) * multiplier))
    return int(round(float(text)))


def sample_uart(capture, probe=0, baudrate=115200, data_bits=8):
    """Sample UART characters out of ``capture`` at ``baudrate``.

    Detects a start bit on a falling edge and samples the middle of every bit,
    so the result does not depend on the signal being an exact multiple of the
    sample rate per bit.
    """
    bits = capture.probe_bits(probe)
    samples_per_bit = float(capture.samplerate) / float(baudrate)
    found = []
    position = 1
    while position < len(bits):
        if bits[position - 1] != 1 or bits[position] != 0:
            position += 1
            continue
        character = _sample_character(bits, position, samples_per_bit, data_bits)
        if character is None:
            position += 1
            continue
        found.append(character)
        position = character.stop_sample + 1
    return found


def uart_bytes(capture, probe=0, baudrate=115200, data_bits=8):
    return bytes(bytearray(character.value
                           for character in sample_uart(capture, probe, baudrate, data_bits)))


def uart_packets(capture, probe=0, baudrate=115200, data_bits=8, rxtx=0):
    """Return the uart packet stream for the whole capture."""
    packets = []
    for character in sample_uart(capture, probe, baudrate, data_bits):
        packets.extend(character.packets(rxtx))
    return packets


def _sample_character(bits, edge, samples_per_bit, data_bits):
    start_bit = sample_span(edge, samples_per_bit)
    data = []
    for index in range(data_bits):
        sample = int(round(edge + (1.5 + index) * samples_per_bit))
        if sample >= len(bits):
            return None
        span = sample_span(edge + (1 + index) * samples_per_bit, samples_per_bit)
        data.append([bits[sample], span[0], span[1]])
    stop_sample = int(round(edge + (1.5 + data_bits) * samples_per_bit))
    if stop_sample >= len(bits) or bits[stop_sample] != 1:
        return None
    stop_bit = sample_span(edge + (1 + data_bits) * samples_per_bit, samples_per_bit)
    value = 0
    for index, bit in enumerate(data):
        value |= bit[0] << index
    return SampledByte(value, data, start_bit, stop_bit, stop_sample)


def _extract_bits(data, unitsize, probe):
    byte_index = probe // 8
    if byte_index >= unitsize:
        return bytearray(len(data) // unitsize)
    mask = 1 << (probe % 8)
    table = bytes(bytearray(1 if value & mask else 0 for value in range(256)))
    return data[byte_index::unitsize].translate(table)
