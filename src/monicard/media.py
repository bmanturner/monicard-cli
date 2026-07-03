from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

DEFAULT_MEDIA_WIDTH = 240
DEFAULT_MEDIA_HEIGHT = 320
DEFAULT_MEDIA_SIZE = (DEFAULT_MEDIA_WIDTH, DEFAULT_MEDIA_HEIGHT)

_IMAGE_EXTENSIONS = {".gif", ".jpg", ".jpeg", ".png"}
_VIDEO_EXTENSIONS = {".avi", ".m4v", ".mjpeg", ".mov", ".mp4", ".webm"}
_JPEG_SOF_MARKERS = {
    0xC0,
    0xC1,
    0xC2,
    0xC3,
    0xC5,
    0xC6,
    0xC7,
    0xC9,
    0xCA,
    0xCB,
    0xCD,
    0xCE,
    0xCF,
}
_JPEG_STANDALONE_MARKERS = {0x01, *range(0xD0, 0xD9)}


@dataclass(frozen=True)
class MediaMetadata:
    format: str
    width: int | None
    height: int | None
    checked: bool
    note: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "format": self.format,
            "width": self.width,
            "height": self.height,
            "checked": self.checked,
            "note": self.note,
        }


@dataclass(frozen=True)
class MediaGuardrailResult:
    metadata: MediaMetadata | None
    warnings: tuple[str, ...]

    def metadata_dict(self) -> dict[str, object] | None:
        return None if self.metadata is None else self.metadata.to_dict()


def parse_media_size(text: str) -> tuple[int, int]:
    try:
        width_text, height_text = text.lower().split("x", 1)
        width = int(width_text)
        height = int(height_text)
    except ValueError as exc:
        raise ValueError("media size must use WIDTHxHEIGHT, e.g. 240x320") from exc
    if width <= 0 or height <= 0:
        raise ValueError("media width and height must be positive")
    return width, height


def detect_media_metadata(path: Path) -> MediaMetadata | None:
    suffix = path.suffix.lower()
    with path.open("rb") as handle:
        header = handle.read(1024 * 1024)

    if header.startswith(b"\x89PNG\r\n\x1a\n") and len(header) >= 24:
        return MediaMetadata(
            format="png",
            width=int.from_bytes(header[16:20], "big"),
            height=int.from_bytes(header[20:24], "big"),
            checked=True,
        )
    if header[:6] in (b"GIF87a", b"GIF89a") and len(header) >= 10:
        return MediaMetadata(
            format="gif",
            width=int.from_bytes(header[6:8], "little"),
            height=int.from_bytes(header[8:10], "little"),
            checked=True,
        )
    if header.startswith(b"\xff\xd8"):
        size = _jpeg_size(header)
        if size is not None:
            width, height = size
            return MediaMetadata(format="jpeg", width=width, height=height, checked=True)
        return MediaMetadata(format="jpeg", width=None, height=None, checked=False, note="JPEG dimensions were not found in the first 1 MiB")
    if suffix in _VIDEO_EXTENSIONS:
        return MediaMetadata(format=suffix.removeprefix("."), width=None, height=None, checked=False, note="video resolution is not inspected by this CLI")
    if suffix in _IMAGE_EXTENSIONS:
        return MediaMetadata(format=suffix.removeprefix("."), width=None, height=None, checked=False, note="image dimensions could not be read")
    return None


def _jpeg_size(data: bytes) -> tuple[int, int] | None:
    index = 2
    while index + 4 <= len(data):
        if data[index] != 0xFF:
            index += 1
            continue
        while index < len(data) and data[index] == 0xFF:
            index += 1
        if index >= len(data):
            return None
        marker = data[index]
        index += 1
        if marker in _JPEG_STANDALONE_MARKERS:
            continue
        if index + 2 > len(data):
            return None
        segment_length = int.from_bytes(data[index : index + 2], "big")
        if segment_length < 2:
            return None
        segment_start = index + 2
        segment_end = index + segment_length
        if segment_end > len(data):
            return None
        if marker in _JPEG_SOF_MARKERS:
            if segment_start + 5 > len(data):
                return None
            height = int.from_bytes(data[segment_start + 1 : segment_start + 3], "big")
            width = int.from_bytes(data[segment_start + 3 : segment_start + 5], "big")
            return width, height
        index = segment_end
    return None


def media_upload_guardrails(
    path: Path,
    *,
    expected_size: tuple[int, int] = DEFAULT_MEDIA_SIZE,
    strict: bool = False,
    enabled: bool = True,
) -> MediaGuardrailResult:
    if not enabled:
        return MediaGuardrailResult(metadata=None, warnings=())

    metadata = detect_media_metadata(path)
    if metadata is None:
        return MediaGuardrailResult(metadata=None, warnings=())

    warnings: list[str] = []
    expected_width, expected_height = expected_size
    if metadata.width is None or metadata.height is None:
        warnings.append(
            f"Could not verify {metadata.format} resolution; prepare display media as {expected_width}x{expected_height}."
        )
    elif (metadata.width, metadata.height) != expected_size:
        warnings.append(
            f"{metadata.format.upper()} is {metadata.width}x{metadata.height}; MoniCard Web prepares display media as {expected_width}x{expected_height}."
        )

    if strict and warnings:
        raise ValueError(" ".join(warnings))
    return MediaGuardrailResult(metadata=metadata, warnings=tuple(warnings))
