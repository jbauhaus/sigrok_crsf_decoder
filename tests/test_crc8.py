"""CRC8/DVB-S2 known-answer tests.

The table embedded here is copied from the CRSF specification, so the module's
own table is checked against an independent copy rather than against itself.
"""

from crsf import crc8

SPEC_TABLE = bytes(bytearray.fromhex(
    '00 D5 7F AA FE 2B 81 54 29 FC 56 83 D7 02 A8 7D '
    '52 87 2D F8 AC 79 D3 06 7B AE 04 D1 85 50 FA 2F '
    'A4 71 DB 0E 5A 8F 25 F0 8D 58 F2 27 73 A6 0C D9 '
    'F6 23 89 5C 08 DD 77 A2 DF 0A A0 75 21 F4 5E 8B '
    '9D 48 E2 37 63 B6 1C C9 B4 61 CB 1E 4A 9F 35 E0 '
    'CF 1A B0 65 31 E4 4E 9B E6 33 99 4C 18 CD 67 B2 '
    '39 EC 46 93 C7 12 B8 6D 10 C5 6F BA EE 3B 91 44 '
    '6B BE 14 C1 95 40 EA 3F 42 97 3D E8 BC 69 C3 16 '
    'EF 3A 90 45 11 C4 6E BB C6 13 B9 6C 38 ED 47 92 '
    'BD 68 C2 17 43 96 3C E9 94 41 EB 3E 6A BF 15 C0 '
    '4B 9E 34 E1 B5 60 CA 1F 62 B7 1D C8 9C 49 E3 36 '
    '19 CC 66 B3 E7 32 98 4D 30 E5 4F 9A CE 1B B1 64 '
    '72 A7 0D D8 8C 59 F3 26 5B 8E 24 F1 A5 70 DA 0F '
    '20 F5 5F 8A DE 0B A1 74 09 DC 76 A3 F7 22 88 5D '
    'D6 03 A9 7C 28 FD 57 82 FF 2A 80 55 01 D4 7E AB '
    '84 51 FB 2E 7A AF 05 D0 AD 78 D2 07 53 86 2C F9'))

RC_BODY = bytes(bytearray.fromhex(
    '16 DE F3 1E 2C C0 F7 0B F0 81 0F 7C E0 03 00 00 '
    '00 00 00 00 4C 7C E2'))
LINK_BODY = bytes(bytearray.fromhex('14 2E 00 64 0E 00 04 02 00 00 00'))


def reference(data):
    """Bitwise CRC8 with polynomial 0xD5, init 0x00, no reflection."""
    crc = 0x00
    for value in bytearray(data):
        crc ^= value
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0xD5) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc


def test_table_is_the_published_one():
    assert len(crc8.CRC8_TABLE) == 256
    assert bytes(bytearray(crc8.CRC8_TABLE)) == SPEC_TABLE


def test_table_entries_are_the_crc_of_their_index():
    for index in range(256):
        assert crc8.CRC8_TABLE[index] == reference([index])


def test_empty_input():
    assert crc8.crc8(b'') == 0
    assert crc8.crc8(b'') == reference(b'')


def test_single_zero_byte():
    assert crc8.crc8(b'\x00') == 0


def test_matches_the_reference_on_every_single_byte():
    for index in range(256):
        assert crc8.crc8(bytes(bytearray([index]))) == reference([index])


def test_crc_of_the_rc_capture_frame():
    assert crc8.crc8(RC_BODY) == 0x93


def test_crc_of_the_link_capture_frame():
    assert crc8.crc8(LINK_BODY) == 0x28


def test_matches_the_reference_on_the_capture_frames():
    assert crc8.crc8(RC_BODY) == reference(RC_BODY)
    assert crc8.crc8(LINK_BODY) == reference(LINK_BODY)


def test_every_single_bit_flip_is_detected():
    for body in (RC_BODY, LINK_BODY):
        expected = crc8.crc8(body)
        for bit in range(len(body) * 8):
            flipped = bytearray(body)
            flipped[bit // 8] ^= 1 << (bit % 8)
            assert crc8.crc8(bytes(flipped)) != expected


def test_accepts_bytes_lists_and_bytearrays():
    assert crc8.crc8(list(RC_BODY)) == 0x93
    assert crc8.crc8(bytearray(RC_BODY)) == 0x93
