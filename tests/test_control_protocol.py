import unittest

from monicard.control_protocol import (
    CATEGORY_CONTROL,
    encode_control,
    encode_delete_card,
    encode_read_card_by_id,
    encode_read_card_info,
    encode_read_cards_count,
    encode_read_carousel,
    encode_read_control_info,
    encode_set_card_info,
    encode_set_carousel,
    encode_write_control_info,
    parse_control_settings,
)


class ControlProtocolTests(unittest.TestCase):
    def test_control_category_and_command_header_are_little_endian(self) -> None:
        self.assertEqual(CATEGORY_CONTROL, 0x1F)
        self.assertEqual(encode_control(0x1234, b"xy"), b"\x34\x12xy")

    def test_card_command_encoders_use_expected_bodies(self) -> None:
        cases = (
            ("read card info", encode_read_card_info(), b"\x10\x00\x01"),
            ("set card info", encode_set_card_info("caf\xe9"), b"\x0e\x00caf\xc3\xa9"),
            ("read cards count", encode_read_cards_count(), b"\x24\x00\x01"),
            ("read card by id", encode_read_card_by_id(0x123), b"\x26\x00\x01\x23"),
            ("delete card", encode_delete_card(0x7F), b"\x28\x00\x02\x7f"),
        )

        for name, packet, expected in cases:
            with self.subTest(name=name):
                self.assertEqual(packet, expected)

    def test_settings_command_encoders_use_read_and_write_bodies(self) -> None:
        settings = b"\x00\x01\x00\x01\x00\x01\xaa\xbb"

        self.assertEqual(encode_read_control_info(), b"\x18\x00\x01")
        self.assertEqual(encode_write_control_info(settings), b"\x18\x00\x02" + settings)
        with self.assertRaisesRegex(ValueError, "exactly 8 bytes"):
            encode_write_control_info(settings[:-1])

    def test_carousel_command_encoders_use_little_endian_seconds(self) -> None:
        self.assertEqual(encode_read_carousel(), b"\x2c\x00\x01")
        self.assertEqual(encode_set_carousel(300), b"\x2a\x00\x2c\x01")

    def test_parse_control_settings_maps_zero_bytes_to_disabled_flags(self) -> None:
        settings = parse_control_settings(b"\x00\x01\x00\x01\x00\x01\xaa\xbb")

        self.assertTrue(settings.disable_broadcast)
        self.assertFalse(settings.disable_buzzer)
        self.assertTrue(settings.disable_vibration)
        self.assertFalse(settings.disable_light)
        self.assertTrue(settings.disable_interest_sensing)
        self.assertFalse(settings.disable_ambience_light)
        self.assertEqual(settings.raw_bytes, b"\x00\x01\x00\x01\x00\x01\xaa\xbb")


if __name__ == "__main__":
    unittest.main()
