"""Remote control system payloads: 0x28, 0x29, 0x2B, 0x2C, 0x2D and 0x32.

The entries are built from the field values the specification gives rather
than pasted hex, so a wrong offset shows up as a wrong reading in the
failure. The two command frames are pasted hex, because the bytes and the two
CRCs inside them are the point of those tests.

A direct command carries a second CRC at the end of its payload, over the
frame type, the routing bytes, the command id and the command payload, with
polynomial 0xBA instead of the frame's 0xD5. ``command_frame()`` computes it,
so a test that wants a mismatch has to ask for one.
"""

import harness
from crsf import Decoder, crc8, frames
from crsf.pd import (ANN_CHECKSUM, ANN_ERROR, ANN_FIELD, ANN_ROUTE, ANN_TYPE,
                     ANN_WARNING)
from crsf.payloads import rcs

DEVICE = 0xEE
HOST = 0xC8


def be(value, size, signed=False):
    """Big endian bytes of ``value``, the way every CRSF field is stored."""
    return int(value).to_bytes(size, 'big', signed=signed)


def text(value):
    return value.encode('utf-8') + b'\x00'


def decode(data, flush=False):
    return harness.run(Decoder, harness.uart_packets(bytes(data)),
                       flush=flush)


def texts(annotations, class_id):
    return [entry for _, _, annotation_class, entry in annotations
            if annotation_class == class_id]


def entry_frame(number, remaining, body, dest=HOST, origin=DEVICE):
    payload = bytes(bytearray([number, remaining])) + bytes(body)
    return harness.frame(origin, rcs.PARAM_ENTRY, payload, dest=dest,
                         origin=origin)


def write_frame(number, value, dest=HOST, origin=DEVICE):
    payload = bytes(bytearray([number])) + bytes(value)
    return harness.frame(origin, rcs.PARAM_WRITE, payload, dest=dest,
                         origin=origin)


def read_frame(number, chunk, dest=HOST, origin=DEVICE):
    payload = bytes(bytearray([number, chunk]))
    return harness.frame(origin, rcs.PARAM_READ, payload, dest=dest,
                         origin=origin)


def device_info_payload(name, serial, hardware, firmware, parameters,
                        version):
    return (text(name).ljust(rcs.DEVICE_INFO_NAME_BYTES, b'\x00')
            + be(serial, 4) + be(hardware, 4) + be(firmware, 4)
            + bytes(bytearray([parameters, version])))


def device_info_frame(payload, dest=HOST, origin=DEVICE):
    return harness.frame(origin, rcs.DEVICE_INFO, payload, dest=dest,
                         origin=origin)


def command_frame(group, arguments=b'', crc=None, dest=HOST, origin=DEVICE):
    covered = (bytes(bytearray([rcs.DIRECT_COMMAND, dest, origin, group]))
               + bytes(arguments))
    if crc is None:
        crc = crc8.command_crc8(covered)
    payload = (bytes(bytearray([group])) + bytes(arguments)
               + bytes(bytearray([crc])))
    return harness.frame(origin, rcs.DIRECT_COMMAND, payload, dest=dest,
                         origin=origin)


def entry_fields(body, number=0):
    entries, _, _ = rcs.decode_entry(number, body)
    return tuple(entry.text for entry in entries)


FLOAT_BODY = (bytes(bytearray([0, rcs.DATA_FLOAT])) + text('Rate')
              + be(125, 4, True) + be(99, 4, True) + be(200, 4, True)
              + be(150, 4, True) + bytes(bytearray([1])) + be(5, 4, True)
              + text('deg/s'))

SELECTION_BODY = (bytes(bytearray([0, rcs.DATA_SELECTION])) + text('Mode')
                  + text('4fps;50fps;150fps') + bytes(bytearray([1, 0, 2, 0]))
                  + text(''))

STRING_BODY = (bytes(bytearray([0, rcs.DATA_STRING])) + text('Pilot')
               + text('Bob') + bytes(bytearray([16])))

FOLDER_BODY = (bytes(bytearray([0, rcs.DATA_FOLDER])) + text('ROOT')
               + bytes(bytearray([1, 2, 3, rcs.FOLDER_END])))

INFO_BODY = (bytes(bytearray([0, rcs.DATA_INFO])) + text('Version')
             + text('1.2.3'))

COMMAND_BODY = (bytes(bytearray([0, rcs.DATA_COMMAND])) + text('Bind')
                + bytes(bytearray([1, 5])) + text('Binding'))

UINT8_BODY = (bytes(bytearray([0, rcs.DATA_UINT8])) + text('Power')
              + bytes(bytearray([3, 0, 5, 1])) + text('mW'))


def test_a_device_info_frame_names_every_field():
    payload = device_info_payload('TBS CROSSFIRE TX', 0x01020304, 0x0A0B0C0D,
                                  0x00010203, 42, 2)
    _, annotations = decode(device_info_frame(payload))
    assert texts(annotations, ANN_TYPE) == ['Device info (0x29)']
    assert texts(annotations, ANN_FIELD) == [
        'Device name: TBS CROSSFIRE TX',
        'Serial number: 16909060',
        'Hardware id: 0x0A0B0C0D',
        'Firmware id: 0x00010203',
        'Parameters: 42',
        'Parameter version: 2',
    ]
    assert texts(annotations, ANN_WARNING) == []


def test_the_device_name_field_stops_at_the_null_terminator():
    payload = device_info_payload('AB', 1, 2, 3, 4, 5)
    payload = payload[:2] + b'\x00' + b'X' * 29 + payload[32:]
    entries, warnings = rcs.decode(rcs.DEVICE_INFO, payload)
    assert warnings == []
    assert entries[0].text == 'Device name: AB'
    assert (entries[0].offset, entries[0].size) == (0, 3)


def test_an_empty_device_name_is_labelled_instead_of_blank():
    payload = device_info_payload('', 1, 2, 3, 4, 5)
    entries, _ = rcs.decode(rcs.DEVICE_INFO, payload)
    assert entries[0].text == 'Device name: (empty)'


def test_a_device_info_payload_shorter_than_46_bytes_decodes_nothing():
    payload = device_info_payload('TBS', 1, 2, 3, 4, 5)[:20]
    entries, warnings = rcs.decode(rcs.DEVICE_INFO, payload)
    assert entries == []
    assert warnings[0][0] is None
    assert warnings[0][1][0] == 'Device info need 46 payload bytes, got 20'


def test_a_device_info_payload_longer_than_46_bytes_keeps_its_fields():
    payload = device_info_payload('TBS', 1, 2, 3, 4, 5) + b'\xAA\xBB'
    entries, warnings = rcs.decode(rcs.DEVICE_INFO, payload)
    assert len(entries) == 6
    assert warnings[0][1][0].endswith('(+2 trailing bytes)')


def test_a_device_ping_target_is_its_destination_address():
    ping = harness.frame(0xC8, rcs.DEVICE_PING, b'', dest=0xEC, origin=0xC8)
    _, annotations = decode(ping)
    assert texts(annotations, ANN_ROUTE) == [
        'dest CRSF receiver (0xEC), origin Flight controller (0xC8)']
    assert texts(annotations, ANN_FIELD) == ['Ping target: CRSF receiver (0xEC)']


def test_a_broadcast_ping_names_all_devices():
    ping = harness.frame(0xC8, rcs.DEVICE_PING, b'', dest=0x00, origin=0xC8)
    _, annotations = decode(ping)
    assert texts(annotations, ANN_FIELD) == ['Ping target: all devices (0x00)']


def test_every_extended_type_annotates_its_routing():
    cases = [
        (harness.frame(0xC8, 0x28, b'', dest=0xEE, origin=0xEA),
         'dest CRSF transmitter module (0xEE), origin remote control (0xEA)'),
        (device_info_frame(device_info_payload('TBS', 1, 2, 3, 4, 5)),
         'dest Flight controller (0xC8), origin CRSF transmitter module (0xEE)'),
        (entry_frame(1, 0, FLOAT_BODY),
         'dest Flight controller (0xC8), origin CRSF transmitter module (0xEE)'),
        (read_frame(1, 0),
         'dest Flight controller (0xC8), origin CRSF transmitter module (0xEE)'),
        (write_frame(1, b'\x01'),
         'dest Flight controller (0xC8), origin CRSF transmitter module (0xEE)'),
        (command_frame(0x13, b'\x01'),
         'dest Flight controller (0xC8), origin CRSF transmitter module (0xEE)'),
    ]
    for data, route in cases:
        _, annotations = decode(data)
        assert texts(annotations, ANN_ROUTE) == [route]


def test_a_float_parameter_entry_decodes_its_reading_and_its_scaling():
    assert entry_fields(FLOAT_BODY) == (
        'Parent folder: 0',
        'Type: float',
        'Name: Rate',
        'Value: 12.5 (125)',
        'Min: 9.9 (99)',
        'Max: 20.0 (200)',
        'Default: 15.0 (150)',
        'Step: 0.5 (5)',
        'Unit: deg/s',
    )


def test_a_text_selection_entry_names_its_options_and_its_current_one():
    assert entry_fields(SELECTION_BODY) == (
        'Parent folder: 0',
        'Type: text selection',
        'Name: Mode',
        'Options: 4fps;50fps;150fps',
        'Value: 50fps (1)',
        'Min: 4fps (0)',
        'Max: 150fps (2)',
        'Default: 4fps (0)',
    )


def test_a_string_entry_shows_its_text_and_its_maximum_length():
    assert entry_fields(STRING_BODY) == (
        'Parent folder: 0',
        'Type: string',
        'Name: Pilot',
        'Value: Bob',
        'Max length: 16',
    )


def test_a_folder_entry_lists_its_children():
    assert entry_fields(FOLDER_BODY) == (
        'Parent folder: 0',
        'Type: folder',
        'Name: ROOT',
        'Children: 1, 2, 3',
    )


def test_a_folder_without_children_says_so():
    body = bytes(bytearray([0, rcs.DATA_FOLDER])) + text('ROOT') + b'\xFF'
    assert entry_fields(body)[-1] == 'Children: (none)'


def test_an_info_entry_shows_its_text():
    assert entry_fields(INFO_BODY)[-1] == 'Info: 1.2.3'


def test_a_command_entry_shows_its_status_timeout_and_info():
    assert entry_fields(COMMAND_BODY) == (
        'Parent folder: 0',
        'Type: command',
        'Name: Bind',
        'Status: start',
        'Timeout: 500ms',
        'Info: Binding',
    )


def test_an_unknown_command_status_is_labelled_not_guessed():
    body = (bytes(bytearray([0, rcs.DATA_COMMAND])) + text('Bind')
            + bytes(bytearray([9, 0])) + text(''))
    assert entry_fields(body)[3] == 'Status: unknown (9)'


def test_a_deprecated_integer_entry_reads_at_its_own_width():
    assert entry_fields(UINT8_BODY) == (
        'Parent folder: 0',
        'Type: uint8',
        'Name: Power',
        'Value: 3',
        'Min: 0',
        'Max: 5',
        'Default: 1',
        'Unit: mW',
    )


def test_the_hidden_bit_is_reported_without_changing_the_type():
    body = bytes(bytearray([0, rcs.DATA_FOLDER | rcs.HIDDEN_BIT])) + text('ROOT')
    fields = entry_fields(body)
    assert fields[1] == 'Type: folder (hidden)'
    assert fields[0] == 'Parent folder: 0'


def test_an_unknown_data_type_shows_the_bytes_it_could_not_read():
    body = bytes(bytearray([0, 0x0E])) + text('Mystery') + b'\x11\x22'
    fields = entry_fields(body)
    assert fields[1] == 'Type: unknown (0x0E)'
    assert fields[2] == 'Name: Mystery'
    assert fields[3] == 'Data: 11 22'


def test_an_out_of_range_entry_names_its_type():
    body = bytes(bytearray([0, rcs.DATA_OUT_OF_RANGE]))
    assert entry_fields(body)[1] == 'Type: out of range'


def test_a_parameter_entry_carries_its_chunk_header():
    _, annotations = decode(entry_frame(7, 0, FLOAT_BODY))
    assert texts(annotations, ANN_FIELD)[0] == 'Param 7: last chunk'


def test_a_parameter_split_over_three_chunks_is_decoded_once():
    body = FLOAT_BODY
    parts = (body[:5], body[5:19], body[19:])
    data = b''.join(entry_frame(9, 2 - index, part)
                    for index, part in enumerate(parts))
    decoder, annotations = decode(data)
    fields = texts(annotations, ANN_FIELD)
    assert fields[:3] == ['Param 9: 2 chunks remaining',
                          'Param 9: 1 chunk remaining',
                          'Param 9: last chunk']
    assert fields[3:6] == ['Parent folder: 0', 'Type: float', 'Name: Rate']
    assert 'Value: 12.5 (125)' in fields
    assert fields.count('Type: float') == 1
    assert decoder.param_chunks == {}


def test_chunks_of_two_parameters_do_not_mix():
    data = (entry_frame(1, 1, FLOAT_BODY[:5])
            + entry_frame(2, 0, STRING_BODY)
            + entry_frame(1, 0, FLOAT_BODY[5:]))
    _, annotations = decode(data)
    fields = texts(annotations, ANN_FIELD)
    assert 'Name: Rate' in fields
    assert 'Name: Pilot' in fields
    assert 'Value: 12.5 (125)' in fields


def test_reset_drops_the_pending_chunks_and_the_parameter_types():
    decoder, _ = decode(entry_frame(1, 1, FLOAT_BODY[:5]))
    assert decoder.param_chunks
    decoder.reset()
    assert decoder.param_chunks == {}
    assert decoder.param_info == {}


def test_a_short_parameter_entry_warns_instead_of_raising():
    data = harness.frame(DEVICE, rcs.PARAM_ENTRY, b'\x09', dest=HOST,
                         origin=DEVICE)
    _, annotations = decode(data)
    assert texts(annotations, ANN_FIELD) == []
    assert texts(annotations, ANN_WARNING)[-1] == (
        'Parameter entry needs 2 payload bytes for its chunk header, got 1')


def test_a_parameter_entry_body_that_names_no_type_warns():
    _, annotations = decode(entry_frame(9, 0, b'\x00'))
    assert texts(annotations, ANN_FIELD) == ['Param 9: last chunk']
    assert texts(annotations, ANN_WARNING)[-1] == (
        'Parameter settings entry for parameter 9 needs 2 payload bytes after '
        'its chunk header, got 1')


def test_a_parameter_read_names_its_number_and_chunk():
    _, annotations = decode(read_frame(26, 3))
    assert texts(annotations, ANN_FIELD) == ['Param number: 26', 'Chunk: 3']


def test_a_write_before_any_entry_shows_the_raw_value_bytes():
    _, annotations = decode(write_frame(26, b'\x01\x02'))
    assert texts(annotations, ANN_FIELD) == ['Param 26', 'Value: 01 02']


def test_a_write_uses_the_type_of_the_last_entry_of_that_parameter():
    data = entry_frame(3, 0, FLOAT_BODY) + write_frame(3, be(250, 4, True))
    _, annotations = decode(data)
    assert texts(annotations, ANN_FIELD)[-2:] == ['Param 3 (Rate)',
                                                  'Value: 25.0 (250)']


def test_a_write_of_a_selection_reports_the_option_not_its_index():
    data = entry_frame(4, 0, SELECTION_BODY) + write_frame(4, b'\x02')
    _, annotations = decode(data)
    assert texts(annotations, ANN_FIELD)[-1] == 'Value: 150fps (2)'


def test_a_write_of_a_string_reports_its_text():
    data = entry_frame(5, 0, STRING_BODY) + write_frame(5, text('Alice'))
    _, annotations = decode(data)
    assert texts(annotations, ANN_FIELD)[-1] == 'Value: Alice'


def test_a_write_of_a_command_reports_its_status():
    data = entry_frame(6, 0, COMMAND_BODY) + write_frame(6, b'\x02')
    _, annotations = decode(data)
    assert texts(annotations, ANN_FIELD)[-1] == 'Status: progress'


def test_a_write_shorter_than_its_parameter_type_falls_back_to_raw_bytes():
    data = entry_frame(3, 0, FLOAT_BODY) + write_frame(3, b'\x01\x02')
    _, annotations = decode(data)
    assert texts(annotations, ANN_FIELD)[-1] == 'Value: 01 02'


def test_an_empty_write_warns_instead_of_raising():
    data = harness.frame(DEVICE, rcs.PARAM_WRITE, b'', dest=HOST, origin=DEVICE)
    _, annotations = decode(data)
    assert texts(annotations, ANN_FIELD) == []
    assert texts(annotations, ANN_WARNING)[-1] == (
        'Parameter value write needs a parameter number, got 0 payload bytes')


def test_the_two_command_frames_of_the_specification_decode_and_check_their_crc():
    enable = bytes(bytearray.fromhex('C8 07 32 EE 13 13 01 66 06'))
    disable = bytes(bytearray.fromhex('C8 07 32 EE 13 13 02 12 8E'))
    _, annotations = decode(enable)
    assert texts(annotations, ANN_FIELD) == ['Command: RC over WiFi (0x13)',
                                             'Subcommand: Enable (0x01)']
    assert texts(annotations, ANN_CHECKSUM) == ['CRC ok (0x06)',
                                                'Command CRC ok (0x66)']
    _, annotations = decode(disable)
    assert texts(annotations, ANN_FIELD) == ['Command: RC over WiFi (0x13)',
                                             'Subcommand: Disable (0x02)']
    assert texts(annotations, ANN_CHECKSUM) == ['CRC ok (0x8E)',
                                                'Command CRC ok (0x12)']


def test_a_command_ack_names_the_command_its_action_and_its_information():
    data = command_frame(rcs.COMMAND_ACK, bytes(bytearray([0x13, 0x01]))
                         + text('OK'))
    _, annotations = decode(data)
    assert texts(annotations, ANN_FIELD) == [
        'Command: Command ACK (0xFF)',
        'ACK for command: 0x13',
        'Action: target already took action',
        'Info: OK',
    ]
    assert texts(annotations, ANN_ERROR) == []


def test_a_command_ack_that_did_nothing_says_so():
    data = command_frame(rcs.COMMAND_ACK, bytes(bytearray([0x13, 0x00])) + text(''))
    _, annotations = decode(data)
    assert texts(annotations, ANN_FIELD)[2] == (
        'Action: not executed (unknown command or no function yet)')


def test_a_command_argument_is_named_and_united():
    data = command_frame(0x08, bytes(bytearray([0x02])) + be(5740, 2))
    _, annotations = decode(data)
    assert texts(annotations, ANN_FIELD) == ['Command: VTX (0x08)',
                                             'Subcommand: Set frequency (0x02)',
                                             'Frequency: 5740MHz']


def test_an_unknown_command_group_shows_the_payload_it_cannot_name():
    data = command_frame(0x33, b'\xAA\xBB')
    _, annotations = decode(data)
    assert texts(annotations, ANN_FIELD) == ['Command: unknown (0x33)',
                                             'Data: AA BB']
    assert texts(annotations, ANN_ERROR) == []


def test_an_unknown_subcommand_is_labelled_not_guessed():
    data = command_frame(0x10, b'\x0E')
    _, annotations = decode(data)
    assert texts(annotations, ANN_FIELD) == ['Command: Crossfire (0x10)',
                                             'Subcommand: unknown (0x0E)']


def test_a_command_argument_that_is_text_is_read_to_its_terminator():
    data = command_frame(0x22, b'\x01' + text('Hello'))
    _, annotations = decode(data)
    assert texts(annotations, ANN_FIELD) == [
        'Command: Screen (0x22)',
        'Subcommand: Pop-up message start (0x01)',
        'Text: Hello',
    ]


def test_a_command_crc_error_is_an_error_and_keeps_the_fields():
    data = command_frame(0x13, b'\x01', crc=0x00)
    _, annotations = decode(data)
    assert texts(annotations, ANN_FIELD) == ['Command: RC over WiFi (0x13)',
                                             'Subcommand: Enable (0x01)']
    expected = crc8.command_crc8(bytes(bytearray([0x32, HOST, DEVICE,
                                                  0x13, 0x01])))
    assert texts(annotations, ANN_ERROR) == [
        'Command CRC error (expected 0x%02X, got 0x00)' % expected]


def test_the_command_crc_covers_the_routing_bytes():
    payload = bytes(bytearray([0x13, 0x01, 0x66]))
    other = harness.frame(DEVICE, rcs.DIRECT_COMMAND, payload, dest=0xEC,
                          origin=DEVICE)
    _, annotations = decode(other)
    assert texts(annotations, ANN_ERROR) == [
        'Command CRC error (expected 0x%02X, got 0x66)'
        % crc8.command_crc8(bytes(bytearray([0x32, 0xEC, DEVICE, 0x13, 0x01])))]


def test_a_command_without_room_for_its_crc_warns():
    data = harness.frame(DEVICE, rcs.DIRECT_COMMAND, b'\x13', dest=HOST,
                         origin=DEVICE)
    _, annotations = decode(data)
    assert texts(annotations, ANN_FIELD) == []
    assert texts(annotations, ANN_WARNING)[-1] == (
        'Direct command needs a command id and a command CRC, got 1 payload '
        'bytes')


def test_the_command_crc_table_matches_the_specification():
    spec_table = bytes(bytearray.fromhex(
        '00 BA CE 74 26 9C E8 52 4C F6 82 38 6A D0 A4 1E '
        '98 22 56 EC BE 04 70 CA D4 6E 1A A0 F2 48 3C 86 '
        '8A 30 44 FE AC 16 62 D8 C6 7C 08 B2 E0 5A 2E 94 '
        '12 A8 DC 66 34 8E FA 40 5E E4 90 2A 78 C2 B6 0C '
        'AE 14 60 DA 88 32 46 FC E2 58 2C 96 C4 7E 0A B0 '
        '36 8C F8 42 10 AA DE 64 7A C0 B4 0E 5C E6 92 28 '
        '24 9E EA 50 02 B8 CC 76 68 D2 A6 1C 4E F4 80 3A '
        'BC 06 72 C8 9A 20 54 EE F0 4A 3E 84 D6 6C 18 A2 '
        'E6 5C 28 92 C0 7A 0E B4 AA 10 64 DE 8C 36 42 F8 '
        '7E C4 B0 0A 58 E2 96 2C 32 88 FC 46 14 AE DA 60 '
        '6C D6 A2 18 4A F0 84 3E 20 9A EE 54 06 BC C8 72 '
        'F4 4E 3A 80 D2 68 1C A6 B8 02 76 CC 9E 24 50 EA '
        '48 F2 86 3C 6E D4 A0 1A 04 BE CA 70 22 98 EC 56 '
        'D0 6A 1E A4 F6 4C 38 82 9C 26 52 E8 BA 00 74 CE '
        'C2 78 0C B6 E4 5E 2A 90 8E 34 40 FA A8 12 66 DC '
        '5A E0 94 2E 7C C6 B2 08 16 AC D8 62 30 8A FE 44'))
    assert bytes(bytearray(crc8.COMMAND_CRC8_TABLE)) == spec_table


def test_every_extended_type_of_the_registry_is_named_by_the_decoder():
    for frame_type in range(frames.EXTENDED_HEADER_FIRST_TYPE, 0x100):
        spec = frames.get(frame_type)
        if spec is None:
            continue
        if not spec.recognised_only:
            assert hasattr(Decoder, 'decode_' + spec.handler), spec.name
