import unittest

from monicard.watchface_protocol import (
    CATEGORY_FILE,
    crc32_mpeg2,
    encode_file_data,
    encode_file_info,
    encode_file_send_end,
    encode_file_send_start,
    encode_start,
    encode_transfer_end,
    prepare_transfer_bytes,
)


class WatchfaceProtocolTests(unittest.TestCase):
    def test_wfpush2_category_and_request_header_shapes(self) -> None:
        self.assertEqual(CATEGORY_FILE, 0x04)

        cases = (
            (
                "start",
                encode_start(0x01020304, file_type=0x0003, phone_type=0x02),
                b"\x00\x00\x07\x00\x03\x00\x02\x04\x03\x02\x01",
            ),
            (
                "file info",
                encode_file_info(0x01020304),
                b"\x0d\x00\x04\x00\x04\x03\x02\x01",
            ),
            (
                "file start",
                encode_file_send_start(0x01020304, "face.bin"),
                b"\x02\x00\x0e\x00\x04\x03\x02\x01\x08\x00face.bin",
            ),
            (
                "data",
                encode_file_data(0x01020304, b"chunk"),
                b"\x04\x00\x09\x00\x04\x03\x02\x01chunk",
            ),
            (
                "file end",
                encode_file_send_end(),
                b"\x06\x00\x02\x00\x00\x00",
            ),
            (
                "transfer end",
                encode_transfer_end(),
                b"\x08\x00\x00\x00",
            ),
        )

        for name, packet, expected in cases:
            with self.subTest(name=name):
                self.assertEqual(packet, expected)
                body_length = int.from_bytes(packet[2:4], "little")
                self.assertEqual(body_length, len(packet) - 4)

    def test_crc32_mpeg2_matches_standard_check_vector(self) -> None:
        self.assertEqual(crc32_mpeg2(b"123456789"), 0x0376E6E7)

    def test_prepare_transfer_bytes_pads_before_crc_and_appends_crc_little_endian(self) -> None:
        transfer = prepare_transfer_bytes(b"abcde")

        self.assertEqual(transfer.raw_length, 5)
        self.assertEqual(transfer.aligned_length, 8)
        self.assertEqual(transfer.crc, 0x3AB14693)
        self.assertEqual(transfer.payload, b"abcde\x00\x00\x00\x93\x46\xb1\x3a")


if __name__ == "__main__":
    unittest.main()
