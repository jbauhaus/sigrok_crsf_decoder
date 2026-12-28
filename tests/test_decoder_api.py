"""The contract libsigrokdecode loads this decoder against.

Nothing here decodes a particular frame type: it checks the declarations the C
side reads before a single byte arrives, and that every annotation the decoder
emits belongs to one of them.
"""

import random

import pytest
import sigrokdecode as srd

import harness
from crsf import Decoder, frames
from crsf.pd import ANN_CHECKSUM, ANN_FIELD, ANN_FRAME, ANN_WARNING


def every_registered_frame():
    for frame_type, spec in sorted(frames.FRAMES.items()):
        sizes = spec.payload_sizes or (2,)
        for size in sizes:
            extended = spec.header == frames.HEADER_EXTENDED
            yield harness.frame(0xC8, frame_type, bytes(bytearray(size)),
                                dest=0xEE, origin=0xC8, extended=extended)


def corpus():
    """Return a byte stream that reaches every handler and several errors."""
    streams = [b''.join(every_registered_frame()),
               bytes(bytearray.fromhex('C8 00 C8 FF C8 3F 00 01 02 03 04'))]
    for seed in range(16):
        generator = random.Random(seed)
        streams.append(bytes(bytearray(generator.getrandbits(8)
                                       for _ in range(48))))
    return streams


def ids_emitted(streams):
    class_ids = set()
    output_ids = set()
    for data in streams:
        decoder, _ = harness.run(Decoder, harness.uart_packets(data),
                                 flush=True)
        for _, _, output_id, put_data in decoder.puts:
            output_ids.add(output_id)
            if output_id == decoder.out_ann:
                class_ids.add(put_data[0])
    return class_ids, output_ids


def test_the_decoder_speaks_the_protocol_decoder_api():
    assert Decoder.api_version == 3
    assert Decoder.id == 'crsf'
    assert Decoder.inputs == ['uart']
    assert Decoder.outputs == ['crsf']
    assert Decoder.license == 'gplv2+'
    for attribute in ('name', 'longname', 'desc'):
        assert isinstance(getattr(Decoder, attribute), str)
        assert getattr(Decoder, attribute)
    assert Decoder.tags


def test_every_annotation_class_is_declared_once():
    identifiers = [class_id for class_id, _ in Decoder.annotations]
    assert len(set(identifiers)) == len(identifiers)
    for class_id, description in Decoder.annotations:
        assert isinstance(class_id, str) and class_id
        assert isinstance(description, str) and description


def test_the_rows_only_reference_declared_annotation_classes():
    declared = list(range(len(Decoder.annotations)))
    row_ids = [row_id for row_id, _, _ in Decoder.annotation_rows]
    assert len(set(row_ids)) == len(row_ids)
    covered = []
    for row_id, description, class_ids in Decoder.annotation_rows:
        assert isinstance(description, str) and description
        assert class_ids
        for class_id in class_ids:
            assert class_id in declared, (row_id, class_id)
            covered.append(class_id)
    assert sorted(covered) == sorted(declared)


def test_the_annotations_and_the_output_are_registered_in_start():
    decoder, _ = harness.run(Decoder, harness.uart_packets(b''))
    assert decoder.registered_outputs == [(srd.OUTPUT_ANN, None),
                                          (srd.OUTPUT_PYTHON, None)]
    assert (decoder.out_ann, decoder.out_proto) == (0, 1)


def test_every_put_uses_a_declared_class_and_a_registered_output():
    class_ids, output_ids = ids_emitted(corpus())
    declared = set(range(len(Decoder.annotations)))
    assert class_ids <= declared
    assert output_ids == {0, 1}
    assert class_ids >= {ANN_FRAME, ANN_FIELD, ANN_CHECKSUM, ANN_WARNING}


def test_every_option_is_declared_the_way_the_loader_reads_it():
    assert isinstance(Decoder.options, tuple)
    seen = set()
    for spec in Decoder.options:
        assert isinstance(spec, dict)
        assert set(spec) <= {'id', 'desc', 'default', 'values'}
        assert 'id' in spec and spec['id'].isidentifier()
        assert 'default' in spec
        seen.add(spec['id'])
        values = spec.get('values')
        if values is None:
            continue
        assert isinstance(values, tuple) and values
        assert spec['default'] in values
        assert len(set(values)) == len(values), spec['id']
        for value in values:
            assert type(value) is type(spec['default']), spec['id']
    assert seen == {spec['id'] for spec in Decoder.options}


def test_the_option_defaults_reach_the_instance_as_a_values_dict():
    decoder, _ = harness.run(Decoder, harness.uart_packets(b''))
    declared = srd.option_defaults(Decoder.options)
    assert decoder.options == declared
    assert set(declared) == {spec['id'] for spec in Decoder.options}


def test_the_stand_in_rejects_an_option_declaration_libsigrok_would():
    with pytest.raises(ValueError):
        srd.option_defaults({'validate_crc': ('Verify', ('yes', 'no'))})
    with pytest.raises(ValueError):
        srd.option_defaults(({'id': 'x', 'desc': 'X', 'values': ('a',)},))
    with pytest.raises(ValueError):
        srd.option_defaults(({'id': 'x', 'desc': 'X', 'default': 1,
                              'values': ('a',)},))
    with pytest.raises(ValueError):
        srd.option_defaults(({'id': 'x', 'desc': 'X', 'default': 1,
                              'values': [1, 2]},))


def test_the_frame_registry_lists_each_type_once():
    specs = list(frames.FRAMES.values())
    names = [spec.name for spec in specs]
    abbreviations = [spec.abbrev for spec in specs]
    assert len(set(names)) == len(names)
    assert len(set(abbreviations)) == len(abbreviations)
    for frame_type, spec in frames.FRAMES.items():
        assert spec.frame_type == frame_type
        assert 0x00 <= frame_type <= 0xFF
        assert spec.name and spec.abbrev
        assert spec.header in (frames.HEADER_BROADCAST, frames.HEADER_EXTENDED)
        assert 1 <= spec.phase <= 6, frame_type
        assert spec.summary, frame_type


def test_the_registry_owns_the_header_layout_of_every_type():
    for frame_type, spec in frames.FRAMES.items():
        assert frames.is_extended(frame_type) == (
            spec.header == frames.HEADER_EXTENDED), frame_type
    assert frames.is_extended(0x34) is False
    assert frames.is_extended(0x3E) is True
    assert frames.is_extended(0x02) is False


def test_payload_sizes_are_a_sorted_tuple_of_documented_sizes():
    for frame_type, spec in frames.FRAMES.items():
        sizes = spec.payload_sizes
        assert isinstance(sizes, tuple), frame_type
        assert list(sizes) == sorted(set(sizes)), frame_type
        for size in sizes:
            assert isinstance(size, int) and 0 <= size <= 60, frame_type
