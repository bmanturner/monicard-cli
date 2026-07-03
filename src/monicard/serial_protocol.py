"""SiFli BLE Serial Transfer packet helpers.

Observed MoniCard-0103 exposes the SiFli serial service. SiFli documents the
packet format as:

    CateID: 1 byte
    Flag:   1 byte
    Length: 2 bytes, present for complete packets and first fragments
    Data:   payload bytes

The SDK serial transport writes 16-bit fields little-endian. Continuation and
last fragments omit the length field.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Iterable

FLAG_COMPLETE = 0x00
FLAG_FIRST = 0x01
FLAG_CONTINUE = 0x02
FLAG_LAST = 0x03

_FLAG_NAMES = {
    FLAG_COMPLETE: "complete",
    FLAG_FIRST: "first",
    FLAG_CONTINUE: "continue",
    FLAG_LAST: "last",
}


class PacketError(ValueError):
    """Raised when a serial transfer packet is malformed."""


@dataclass(frozen=True)
class SerialPacket:
    category_id: int
    flag: int
    payload: bytes
    declared_length: int | None
    raw: bytes

    @property
    def flag_name(self) -> str:
        return _FLAG_NAMES.get(self.flag, f"unknown-0x{self.flag:02x}")

    def to_dict(self) -> dict[str, object]:
        return {
            "category_id": self.category_id,
            "category_hex": f"0x{self.category_id:02x}",
            "flag": self.flag,
            "flag_name": self.flag_name,
            "declared_length": self.declared_length,
            "payload_len": len(self.payload),
            "payload_hex": self.payload.hex(" "),
            "payload_ascii": ascii_preview(self.payload),
            "raw_hex": self.raw.hex(" "),
        }


def _check_byte(name: str, value: int) -> None:
    if not 0 <= value <= 0xFF:
        raise PacketError(f"{name} must fit in one byte: {value!r}")


def ascii_preview(data: bytes | bytearray | memoryview) -> str:
    return "".join(chr(byte) if 32 <= byte < 127 else "." for byte in bytes(data))


def parse_hex(text: str) -> bytes:
    """Parse loose hex: '01 02', '0x01,0x02', '01:02', and '0102'."""

    compact = re.sub(r"(?:0x)|[^0-9a-fA-F]", "", text)
    if len(compact) % 2:
        raise PacketError(f"hex input has odd nibble count: {text!r}")
    return bytes.fromhex(compact)


def encode_packet(
    category_id: int,
    payload: bytes | bytearray | memoryview = b"",
    *,
    flag: int = FLAG_COMPLETE,
    declared_length: int | None = None,
) -> bytes:
    """Encode one SiFli BLE Serial Transfer packet.

    Complete packets and first fragments include the 2-byte little-endian total
    payload length. Continuation and last fragments carry only CateID + Flag +
    fragment payload.
    """

    _check_byte("category_id", category_id)
    _check_byte("flag", flag)
    payload_bytes = bytes(payload)
    if flag == FLAG_COMPLETE:
        total_length = len(payload_bytes) if declared_length is None else declared_length
        if total_length != len(payload_bytes):
            raise PacketError("complete packet declared_length must equal payload length")
        if total_length > 0xFFFF:
            raise PacketError(f"complete packet payload too large: {total_length}")
        return bytes((category_id, flag)) + total_length.to_bytes(2, "little") + payload_bytes
    if flag == FLAG_FIRST:
        total_length = len(payload_bytes) if declared_length is None else declared_length
        if total_length > 0xFFFF:
            raise PacketError(f"fragmented packet payload too large: {total_length}")
        return bytes((category_id, flag)) + total_length.to_bytes(2, "little") + payload_bytes
    return bytes((category_id, flag)) + payload_bytes


def decode_packet(data: bytes | bytearray | memoryview, *, strict: bool = True) -> SerialPacket:
    """Decode one SiFli BLE Serial Transfer packet."""

    raw = bytes(data)
    if len(raw) < 2:
        raise PacketError("packet is shorter than CateID + Flag")
    category_id = raw[0]
    flag = raw[1]
    if flag in (FLAG_COMPLETE, FLAG_FIRST):
        if len(raw) < 4:
            raise PacketError("packet is missing 2-byte length")
        declared_length = int.from_bytes(raw[2:4], "little")
        payload = raw[4:]
        if strict and flag == FLAG_COMPLETE and declared_length != len(payload):
            raise PacketError(f"declared length {declared_length} != payload length {len(payload)}")
        return SerialPacket(category_id, flag, payload, declared_length, raw)
    return SerialPacket(category_id, flag, raw[2:], None, raw)


def fragment_payload(category_id: int, payload: bytes | bytearray | memoryview, *, max_write_size: int) -> list[bytes]:
    """Split payload into serial packets no larger than max_write_size."""

    payload_bytes = bytes(payload)
    if max_write_size < 5:
        raise PacketError("max_write_size must be at least 5 bytes")
    if len(payload_bytes) + 4 <= max_write_size:
        return [encode_packet(category_id, payload_bytes)]

    first_capacity = max_write_size - 4
    rest_capacity = max_write_size - 2
    if first_capacity <= 0 or rest_capacity <= 0:
        raise PacketError("max_write_size is too small for fragmentation")

    packets = [
        encode_packet(
            category_id,
            payload_bytes[:first_capacity],
            flag=FLAG_FIRST,
            declared_length=len(payload_bytes),
        )
    ]
    offset = first_capacity
    while offset < len(payload_bytes):
        next_offset = min(offset + rest_capacity, len(payload_bytes))
        flag = FLAG_LAST if next_offset == len(payload_bytes) else FLAG_CONTINUE
        packets.append(encode_packet(category_id, payload_bytes[offset:next_offset], flag=flag))
        offset = next_offset
    return packets


def decode_packets(frames: Iterable[bytes | bytearray | memoryview], *, strict: bool = True) -> list[SerialPacket]:
    return [decode_packet(frame, strict=strict) for frame in frames]
