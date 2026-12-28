"""The frame coverage matrix, kept honest.

``crsf/frames.py`` claims what the decoder understands. These tests compare
that claim with the handler the registry names and with the payload sizes the
handler actually accepts, so a new type cannot be half added: either it decodes
and its documented lengths are enforced, or it is marked as recognised only and
says so in the annotations.
"""

import harness
from crsf import Decoder, frames
from crsf.pd import ANN_FIELD, ANN_WARNING

PLAN_TYPES = (
    0x02, 0x03, 0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E,
    0x0F, 0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x17, 0x18, 0x1C,
    0x1D, 0x1E, 0x1F, 0x21, 0x22, 0x23, 0x27, 0x28, 0x29, 0x2B, 0x2C,
    0x2D, 0x2E, 0x32, 0x34, 0x3A, 0x3C, 0x7A, 0x7B, 0x7C, 0x7D, 0x80,
    0x88, 0xAA, 0xAC,
)

RECOGNISED_ONLY = (0x0F, 0x10, 0x27)


def decode(frame_type, payload):
    spec = frames.get(frame_type)
    extended = spec.header == frames.HEADER_EXTENDED if spec else None
    data = harness.frame(0xC8, frame_type, bytes(bytearray(payload)),
                         dest=0xEE, origin=0xC8, extended=extended)
    return harness.run(Decoder, harness.uart_packets(data))


def texts(annotations, class_id):
    return [text for _, _, annotation_class, text in annotations
            if annotation_class == class_id]


def length_warnings(annotations):
    return [text for text in texts(annotations, ANN_WARNING)
            if 'payload bytes' in text]


def test_every_frame_type_in_the_plan_is_registered():
    missing = [hex(frame_type) for frame_type in PLAN_TYPES
               if frames.get(frame_type) is None]
    assert missing == []


def test_no_type_is_registered_that_the_plan_does_not_list():
    unexpected = [hex(frame_type) for frame_type in frames.FRAMES
                  if frame_type not in PLAN_TYPES]
    assert unexpected == []


def test_every_registered_type_either_decodes_or_says_it_does_not():
    for frame_type, spec in sorted(frames.FRAMES.items()):
        if spec.recognised_only:
            assert frame_type in RECOGNISED_ONLY, hex(frame_type)
            assert not spec.handler, hex(frame_type)
            continue
        assert spec.handler, hex(frame_type)
        assert callable(getattr(Decoder, 'decode_' + spec.handler, None)), (
            hex(frame_type), spec.handler)


def test_a_recognised_only_type_says_so_on_the_payload_row():
    for frame_type in RECOGNISED_ONLY:
        _, annotations = decode(frame_type, 2)
        assert any('payload not decoded' in text
                   for text in texts(annotations, ANN_FIELD)), hex(frame_type)


def test_every_declared_payload_size_is_accepted_without_a_length_warning():
    for frame_type, spec in sorted(frames.FRAMES.items()):
        for size in spec.payload_sizes:
            _, annotations = decode(frame_type, size)
            assert length_warnings(annotations) == [], (hex(frame_type), size)


def test_a_payload_shorter_than_the_smallest_size_is_never_silent():
    for frame_type, spec in sorted(frames.FRAMES.items()):
        if not spec.payload_sizes or min(spec.payload_sizes) == 0:
            continue
        size = min(spec.payload_sizes) - 1
        _, annotations = decode(frame_type, size)
        assert length_warnings(annotations) or texts(annotations, ANN_FIELD), (
            hex(frame_type), size)


def longest_payload(header):
    """Return the most payload bytes a frame of that header can carry."""
    routing = 2 if header == frames.HEADER_EXTENDED else 0
    return frames.FRAME_LENGTH_MAX - 1 - routing - 1


def test_a_payload_longer_than_the_largest_size_keeps_its_fields():
    for frame_type, spec in sorted(frames.FRAMES.items()):
        if not spec.payload_sizes or spec.recognised_only:
            continue
        size = max(spec.payload_sizes) + 4
        if size > longest_payload(spec.header):
            continue
        _, annotations = decode(frame_type, size)
        assert texts(annotations, ANN_FIELD), (hex(frame_type), size)
