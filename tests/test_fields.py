"""Typed payload readers and sign-safe unit formatting."""

from crsf import fields


def test_unsigned_readers_are_big_endian():
    data = bytes(bytearray.fromhex('01 02 03 04 05 06 07 08'))
    assert fields.u8(data, 0) == 0x01
    assert fields.u16(data, 0) == 0x0102
    assert fields.u24(data, 0) == 0x010203
    assert fields.u32(data, 0) == 0x01020304
    assert fields.u16(data, 6) == 0x0708


def test_signed_readers_are_twos_complement_big_endian():
    assert fields.i8(b'\xff') == -1
    assert fields.i16(b'\xff\xfe') == -2
    assert fields.i24(b'\xff\xff\xfd') == -3
    assert fields.i32(b'\xff\xff\xff\xfc') == -4
    assert fields.i16(b'\x00\x2e') == 46
    assert fields.i16(b'\x01\xff\xfe', 1) == -2


def test_readers_return_none_past_the_end_of_the_payload():
    data = bytes(bytearray.fromhex('01 02'))
    assert fields.u8(data, 1) == 0x02
    assert fields.u8(data, 2) is None
    assert fields.u16(data, 1) is None
    assert fields.u32(data, 0) is None
    assert fields.u8(data, -1) is None


def test_signed_reinterprets_a_field_width():
    assert fields.signed(0x7F) == 127
    assert fields.signed(0x80) == -128
    assert fields.signed(0xF6) == -10
    assert fields.signed(0x0F, 4) == -1
    assert fields.signed(0x07, 4) == 7


def test_text_reads_up_to_the_terminator():
    data = b'HELLO\x00WORLD'
    assert fields.text(data) == 'HELLO'
    assert fields.text(data, 6) == 'WORLD'
    assert fields.text(b'\x00rest') == ''
    assert fields.text(b'') == ''
    assert fields.text(b'NO TERMINATOR') == 'NO TERMINATOR'


def test_format_signed_never_prints_a_negative_zero():
    assert fields.format_signed(0, 'dB') == '0dB'
    assert fields.format_signed(-0, 'dB') == '0dB'
    assert fields.format_signed(46, 'dB') == '46dB'
    assert fields.format_signed(-46, 'dB') == '-46dB'


def test_format_decimal_keeps_the_requested_places():
    assert fields.format_decimal(12.0, 1, 'V') == '12.0V'
    assert fields.format_decimal(-33.8688, 7, '\u00b0') == '-33.8688000\u00b0'
    assert fields.format_decimal(0.0, 2, 'A') == '0.00A'
    assert fields.format_decimal(-0.001, 2) == '0.00'


def test_unit_formatters():
    assert fields.format_dbm(-46) == '-46dBm'
    assert fields.format_dbm(0) == '0dBm'
    assert fields.format_percent(100) == '100%'
    assert fields.format_speed(12) == '12m/s'
    assert fields.format_cm(-3) == '-3cm'
    assert fields.format_deg(90) == '90\u00b0'
    assert fields.format_us(1500) == '1500\u00b5s'
