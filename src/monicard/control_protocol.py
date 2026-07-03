"""MoniCard control/category 0x1f protocol helpers.

The public monicard-web uploader uses this category for business cards,
received-card management, device settings, and carousel timing.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

CATEGORY_CONTROL = 0x1F
MAX_CARD_INFO_BYTES = 319
DEFAULT_CONTROL_INFO_BYTES = bytes((1, 1, 1, 1, 1, 1, 0, 1))


class CardCommand(IntEnum):
    SET_CARD_INFO = 14
    RESP_CARD_INFO = 15
    READ_CARD_INFO = 16
    RESP_READ_CARD = 17
    SET_TAGS = 34
    RESP_TAGS = 35
    READ_CARDS_COUNT = 36
    RESP_CARDS_COUNT = 37
    READ_CARD_BY_ID = 38
    RESP_CARD_BY_ID = 39
    DELETE_CARD = 40
    RESP_DELETE_CARD = 41


class ControlCommand(IntEnum):
    CONTROL_INFO = 24
    CONTROL_INFO_RESPONSE = 25
    SET_CAROUSEL = 42
    RESP_CAROUSEL = 43
    READ_CAROUSEL = 44
    RESP_CAROUSEL_RD = 45


@dataclass(frozen=True)
class ControlResponse:
    command: int
    body: bytes


@dataclass(frozen=True)
class ControlSettings:
    disable_broadcast: bool
    disable_buzzer: bool
    disable_vibration: bool
    disable_light: bool
    disable_interest_sensing: bool
    disable_ambience_light: bool
    raw_bytes: bytes


def u16le(value: int) -> bytes:
    return int(value).to_bytes(2, "little", signed=False)


def read_u16le(data: bytes | bytearray | memoryview, offset: int = 0) -> int:
    raw = bytes(data)
    return int.from_bytes(raw[offset : offset + 2], "little", signed=False)


def encode_control(command: int, payload: bytes | bytearray | memoryview = b"") -> bytes:
    return u16le(command) + bytes(payload)


def parse_control_response(payload: bytes | bytearray | memoryview) -> ControlResponse:
    raw = bytes(payload)
    if len(raw) < 2:
        raise ValueError("control response payload is shorter than command")
    return ControlResponse(command=read_u16le(raw, 0), body=raw[2:])


def read_status(body: bytes | bytearray | memoryview) -> int | None:
    raw = bytes(body)
    if len(raw) < 2:
        return None
    return read_u16le(raw, 0)


def assert_status_ok(body: bytes | bytearray | memoryview, label: str) -> None:
    status = read_status(body)
    if status not in (None, 0):
        raise RuntimeError(f"{label} failed: status={status} body={bytes(body).hex(' ')}")


def encode_read_card_info() -> bytes:
    return encode_control(CardCommand.READ_CARD_INFO, b"\x01")


def encode_set_card_info(text: str) -> bytes:
    return encode_control(CardCommand.SET_CARD_INFO, text.encode("utf-8")[:MAX_CARD_INFO_BYTES])


def encode_read_cards_count() -> bytes:
    return encode_control(CardCommand.READ_CARDS_COUNT, b"\x01")


def encode_read_card_by_id(card_id: int) -> bytes:
    return encode_control(CardCommand.READ_CARD_BY_ID, bytes((0x01, card_id & 0xFF)))


def encode_delete_card(card_id: int) -> bytes:
    return encode_control(CardCommand.DELETE_CARD, bytes((0x02, card_id & 0xFF)))


def encode_read_control_info() -> bytes:
    return encode_control(ControlCommand.CONTROL_INFO, b"\x01")


def encode_write_control_info(control_info_bytes: bytes | bytearray | memoryview) -> bytes:
    raw = bytes(control_info_bytes)
    if len(raw) != 8:
        raise ValueError("control_info_bytes must be exactly 8 bytes")
    return encode_control(ControlCommand.CONTROL_INFO, b"\x02" + raw)


def encode_read_carousel() -> bytes:
    return encode_control(ControlCommand.READ_CAROUSEL, b"\x01")


def encode_set_carousel(seconds: int) -> bytes:
    clamped = max(0, min(int(seconds), 3600))
    return encode_control(ControlCommand.SET_CAROUSEL, u16le(clamped))


def decode_text_body(body: bytes | bytearray | memoryview) -> str:
    return bytes(body).decode("utf-8", errors="replace").rstrip("\0").strip()


def parse_control_settings(body: bytes | bytearray | memoryview) -> ControlSettings:
    values = bytearray(DEFAULT_CONTROL_INFO_BYTES)
    raw = bytes(body)
    values[: min(len(raw), 8)] = raw[:8]
    return ControlSettings(
        disable_broadcast=values[0] == 0,
        disable_buzzer=values[1] == 0,
        disable_vibration=values[2] == 0,
        disable_light=values[3] == 0,
        disable_interest_sensing=values[4] == 0,
        disable_ambience_light=values[5] == 0,
        raw_bytes=bytes(values),
    )


def build_control_settings_bytes(
    base: ControlSettings | bytes | bytearray | memoryview | None = None,
    *,
    disable_broadcast: bool | None = None,
    disable_buzzer: bool | None = None,
    disable_vibration: bool | None = None,
    disable_light: bool | None = None,
    disable_interest_sensing: bool | None = None,
    disable_ambience_light: bool | None = None,
) -> bytes:
    if isinstance(base, ControlSettings):
        values = bytearray(base.raw_bytes)
    elif base is None:
        values = bytearray(DEFAULT_CONTROL_INFO_BYTES)
    else:
        raw = bytes(base)
        if len(raw) != 8:
            raise ValueError("base settings bytes must be exactly 8 bytes")
        values = bytearray(raw)

    patches = (
        (0, disable_broadcast),
        (1, disable_buzzer),
        (2, disable_vibration),
        (3, disable_light),
        (4, disable_interest_sensing),
        (5, disable_ambience_light),
    )
    for index, disabled in patches:
        if disabled is not None:
            values[index] = 0 if disabled else 1
    return bytes(values)
