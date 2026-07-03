import unittest

from monicard.serial_protocol import (
    FLAG_COMPLETE,
    FLAG_CONTINUE,
    FLAG_FIRST,
    FLAG_LAST,
    PacketError,
    decode_packet,
    encode_packet,
    fragment_payload,
    parse_hex,
)


class SerialProtocolTests(unittest.TestCase):
    def test_complete_packet_encodes_payload_length_little_endian(self) -> None:
        payload = bytes(range(256)) + b"ab"

        packet = encode_packet(0x1F, payload)

        self.assertEqual(packet[:4], b"\x1f\x00\x02\x01")
        decoded = decode_packet(packet)
        self.assertEqual(decoded.category_id, 0x1F)
        self.assertEqual(decoded.flag, FLAG_COMPLETE)
        self.assertEqual(decoded.declared_length, 258)
        self.assertEqual(decoded.payload, payload)

    def test_strict_decode_rejects_complete_packet_length_mismatch(self) -> None:
        with self.assertRaisesRegex(PacketError, "declared length 5 != payload length 3"):
            decode_packet(b"\x1f\x00\x05\x00abc")

    def test_first_fragment_header_carries_total_length_and_first_payload(self) -> None:
        packet = encode_packet(0x1F, b"abcd", flag=FLAG_FIRST, declared_length=0x1234)

        self.assertEqual(packet, b"\x1f\x01\x34\x12abcd")
        decoded = decode_packet(packet)
        self.assertEqual(decoded.flag, FLAG_FIRST)
        self.assertEqual(decoded.declared_length, 0x1234)
        self.assertEqual(decoded.payload, b"abcd")

    def test_continuation_and_last_fragment_headers_omit_length_field(self) -> None:
        for name, flag in (("continuation", FLAG_CONTINUE), ("last", FLAG_LAST)):
            with self.subTest(name=name):
                packet = encode_packet(0x1F, b"abcd", flag=flag)
                self.assertEqual(packet, bytes((0x1F, flag)) + b"abcd")

                decoded = decode_packet(packet)
                self.assertEqual(decoded.flag, flag)
                self.assertIsNone(decoded.declared_length)
                self.assertEqual(decoded.payload, b"abcd")

    def test_fragment_payload_returns_complete_packet_when_it_fits(self) -> None:
        packets = fragment_payload(0x22, b"abcd", max_write_size=8)

        self.assertEqual(packets, [b"\x22\x00\x04\x00abcd"])
        decoded = decode_packet(packets[0])
        self.assertEqual(decoded.flag, FLAG_COMPLETE)
        self.assertEqual(decoded.declared_length, 4)
        self.assertEqual(decoded.payload, b"abcd")

    def test_fragment_payload_uses_shorter_first_capacity_then_rest_capacity(self) -> None:
        cases = (
            (
                "seven-byte writes",
                7,
                b"abcdefghijklm",
                [
                    b"\x22\x01\x0d\x00abc",
                    b"\x22\x02defgh",
                    b"\x22\x03ijklm",
                ],
            ),
            (
                "six-byte writes",
                6,
                b"abcdefghi",
                [
                    b"\x22\x01\x09\x00ab",
                    b"\x22\x02cdef",
                    b"\x22\x03ghi",
                ],
            ),
        )

        for name, max_write_size, payload, expected_packets in cases:
            with self.subTest(name=name):
                packets = fragment_payload(0x22, payload, max_write_size=max_write_size)

                self.assertEqual(packets, expected_packets)
                decoded = [decode_packet(packet) for packet in packets]
                self.assertEqual([packet.flag for packet in decoded], [FLAG_FIRST, FLAG_CONTINUE, FLAG_LAST])
                self.assertEqual([packet.declared_length for packet in decoded], [len(payload), None, None])
                self.assertEqual(b"".join(packet.payload for packet in decoded), payload)
                self.assertTrue(all(len(packet) <= max_write_size for packet in packets))

    def test_parse_hex_accepts_documented_loose_formats(self) -> None:
        cases = {
            "space separated": "01 02 0a",
            "comma separated with prefixes": "0x01,0x02,0x0a",
            "colon separated": "01:02:0A",
            "compact": "01020a",
        }

        for name, text in cases.items():
            with self.subTest(name=name):
                self.assertEqual(parse_hex(text), b"\x01\x02\x0a")

    def test_parse_hex_rejects_odd_nibble_count(self) -> None:
        with self.assertRaisesRegex(PacketError, "odd nibble count"):
            parse_hex("0x01 2")


if __name__ == "__main__":
    unittest.main()
