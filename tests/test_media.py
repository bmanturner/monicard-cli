import tempfile
import unittest
from pathlib import Path

from monicard.media import MediaMetadata, detect_media_metadata, media_upload_guardrails


def write_png(path: Path, width: int, height: int) -> None:
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + b"\x00\x00\x00\rIHDR"
        + width.to_bytes(4, "big")
        + height.to_bytes(4, "big")
        + b"\x08\x02\x00\x00\x00"
    )


def write_gif(path: Path, width: int, height: int) -> None:
    path.write_bytes(
        b"GIF89a"
        + width.to_bytes(2, "little")
        + height.to_bytes(2, "little")
        + b"\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02L\x01\x00;"
    )


class MediaTests(unittest.TestCase):
    def test_detect_media_metadata_reads_png_and_gif_dimensions_from_headers(self) -> None:
        cases = (
            ("png", "card.png", write_png, MediaMetadata(format="png", width=123, height=45, checked=True)),
            ("gif", "card.gif", write_gif, MediaMetadata(format="gif", width=321, height=54, checked=True)),
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            for name, filename, writer, expected in cases:
                with self.subTest(name=name):
                    image_path = Path(tmpdir) / filename
                    writer(image_path, expected.width, expected.height)

                    self.assertEqual(detect_media_metadata(image_path), expected)

    def test_media_upload_guardrails_reports_custom_expected_size_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            image_path = Path(tmpdir) / "wrong-size.gif"
            write_gif(image_path, 320, 240)

            result = media_upload_guardrails(image_path, expected_size=(111, 222), strict=False)

        self.assertEqual(result.metadata, MediaMetadata(format="gif", width=320, height=240, checked=True))
        self.assertEqual(result.warnings, ("GIF is 320x240; MoniCard Web prepares display media as 111x222.",))


if __name__ == "__main__":
    unittest.main()
