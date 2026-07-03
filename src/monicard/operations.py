"""High-level MoniCard operations built on the BLE serial session."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from .control_protocol import (
    CardCommand,
    ControlCommand,
    ControlSettings,
    assert_status_ok as assert_control_status_ok,
    build_control_settings_bytes,
    decode_text_body,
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
    read_u16le,
)
from .session import MoniCardClient
from .watchface_protocol import (
    DEFAULT_CHUNK_SIZE,
    FILE_TYPE_MONICARD_MEDIA,
    FileCommand,
    FileStatus,
    assert_status_ok as assert_file_status_ok,
    chunk_payload,
    encode_file_data,
    encode_file_info,
    encode_file_send_end,
    encode_file_send_start,
    encode_start,
    encode_transfer_end,
    prepare_transfer_bytes,
    read_status,
    read_u32le,
)

ProgressCallback = Callable[[int, int], Awaitable[None] | None]


def settings_to_dict(settings: ControlSettings) -> dict[str, Any]:
    return {
        "disable_broadcast": settings.disable_broadcast,
        "disable_buzzer": settings.disable_buzzer,
        "disable_vibration": settings.disable_vibration,
        "disable_light": settings.disable_light,
        "disable_interest_sensing": settings.disable_interest_sensing,
        "disable_ambience_light": settings.disable_ambience_light,
        "broadcast_enabled": not settings.disable_broadcast,
        "buzzer_enabled": not settings.disable_buzzer,
        "vibration_enabled": not settings.disable_vibration,
        "light_enabled": not settings.disable_light,
        "interest_sensing_enabled": not settings.disable_interest_sensing,
        "ambience_light_enabled": not settings.disable_ambience_light,
        "raw_hex": settings.raw_bytes.hex(" "),
    }


async def read_device_card_info(client: MoniCardClient) -> str:
    body = await client.send_control_command(
        encode_read_card_info(),
        expected_command=CardCommand.RESP_READ_CARD,
    )
    return decode_text_body(body)


async def write_device_card_info(client: MoniCardClient, text: str) -> None:
    body = await client.send_control_command(
        encode_set_card_info(text),
        expected_command=CardCommand.RESP_CARD_INFO,
    )
    assert_control_status_ok(body, "SET_CARD_INFO")


async def read_cards_count(client: MoniCardClient) -> int:
    body = await client.send_control_command(
        encode_read_cards_count(),
        expected_command=CardCommand.RESP_CARDS_COUNT,
    )
    if len(body) >= 2:
        return read_u16le(body, 0)
    if body:
        return body[0]
    return 0


async def read_card_by_id(client: MoniCardClient, card_id: int) -> dict[str, Any]:
    body = await client.send_control_command(
        encode_read_card_by_id(card_id),
        expected_command=CardCommand.RESP_CARD_BY_ID,
    )
    return {
        "id": card_id,
        "raw_hex": body.hex(" "),
        "text": decode_text_body(body),
    }


async def delete_card_by_id(client: MoniCardClient, card_id: int) -> None:
    body = await client.send_control_command(
        encode_delete_card(card_id),
        expected_command=CardCommand.RESP_DELETE_CARD,
    )
    assert_control_status_ok(body, "DELETE_CARD")


async def sync_received_cards(client: MoniCardClient) -> list[dict[str, Any]]:
    count = await read_cards_count(client)
    cards: list[dict[str, Any]] = []
    for card_id in range(count - 1, 0, -1):
        try:
            cards.append(await read_card_by_id(client, card_id))
        except Exception as exc:
            cards.append({"id": card_id, "error": str(exc)})
    return cards


async def read_device_settings(client: MoniCardClient) -> ControlSettings:
    body = await client.send_control_command(
        encode_read_control_info(),
        expected_command=ControlCommand.CONTROL_INFO_RESPONSE,
    )
    return parse_control_settings(body)


async def write_device_settings(
    client: MoniCardClient,
    *,
    disable_broadcast: bool | None = None,
    disable_buzzer: bool | None = None,
    disable_vibration: bool | None = None,
    disable_light: bool | None = None,
    disable_interest_sensing: bool | None = None,
    disable_ambience_light: bool | None = None,
) -> ControlSettings:
    base = await read_device_settings(client)
    raw = build_control_settings_bytes(
        base,
        disable_broadcast=disable_broadcast,
        disable_buzzer=disable_buzzer,
        disable_vibration=disable_vibration,
        disable_light=disable_light,
        disable_interest_sensing=disable_interest_sensing,
        disable_ambience_light=disable_ambience_light,
    )
    body = await client.send_control_command(
        encode_write_control_info(raw),
        expected_command=ControlCommand.CONTROL_INFO_RESPONSE,
    )
    assert_control_status_ok(body, "WRITE_CONTROL_INFO")
    return parse_control_settings(raw)


async def read_carousel_seconds(client: MoniCardClient) -> int:
    body = await client.send_control_command(
        encode_read_carousel(),
        expected_command=ControlCommand.RESP_CAROUSEL_RD,
    )
    return read_u16le(body, 0) if len(body) >= 2 else 0


async def write_carousel_seconds(client: MoniCardClient, seconds: int) -> None:
    body = await client.send_control_command(
        encode_set_carousel(seconds),
        expected_command=ControlCommand.RESP_CAROUSEL,
    )
    assert_control_status_ok(body, "SET_CAROUSEL")


async def upload_bytes(
    client: MoniCardClient,
    *,
    data: bytes,
    remote_name: str,
    file_type: int = FILE_TYPE_MONICARD_MEDIA,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    progress: ProgressCallback | None = None,
) -> dict[str, Any]:
    transfer = prepare_transfer_bytes(data)
    chunks = chunk_payload(transfer.payload, chunk_size=chunk_size)

    start_body = await client.send_file_command(
        encode_start(len(transfer.payload), file_type=file_type),
        expected_command=FileCommand.START_RESPONSE,
    )
    assert_file_status_ok(start_body, "START_RESPONSE")

    file_info_body = await client.send_file_command(
        encode_file_info(len(chunks)),
        expected_command=FileCommand.FILE_INFO_RESPONSE,
    )
    assert_file_status_ok(file_info_body, "FILE_INFO_RESPONSE")

    file_start_body = await client.send_file_command(
        encode_file_send_start(len(transfer.payload), remote_name),
        expected_command=FileCommand.FILE_SEND_START_RESPONSE,
    )
    assert_file_status_ok(file_start_body, "FILE_SEND_START_RESPONSE")

    for index, chunk in enumerate(chunks):
        data_body = await client.send_file_command(
            encode_file_data(index, chunk),
            expected_command=FileCommand.FILE_SEND_DATA_RESPONSE,
            timeout=15.0,
        )
        status = read_status(data_body)
        if status == FileStatus.INDEX_ERROR and len(data_body) >= 6:
            expected_index = read_u32le(data_body, 2)
            raise RuntimeError(f"FILE_SEND_DATA_RESPONSE index error: expected {expected_index}, sent {index}")
        assert_file_status_ok(data_body, f"FILE_SEND_DATA_RESPONSE[{index}]")
        if progress is not None:
            maybe = progress(index + 1, len(chunks))
            if maybe is not None:
                await maybe

    file_end_body = await client.send_file_command(
        encode_file_send_end(),
        expected_command=FileCommand.FILE_SEND_END_RESPONSE,
        timeout=5.0,
    )
    assert_file_status_ok(file_end_body, "FILE_SEND_END_RESPONSE")

    end_body = await client.send_file_command(
        encode_transfer_end(),
        expected_command=FileCommand.END_RESPONSE,
        timeout=5.0,
    )
    assert_file_status_ok(end_body, "END_RESPONSE")

    return {
        "remote_name": remote_name,
        "file_type": file_type,
        "raw_bytes": transfer.raw_length,
        "aligned_bytes": transfer.aligned_length,
        "transfer_bytes": len(transfer.payload),
        "crc": f"0x{transfer.crc:08x}",
        "chunks": len(chunks),
        "chunk_size": chunk_size,
        "responses": {
            "start": start_body.hex(" "),
            "file_info": file_info_body.hex(" "),
            "file_start": file_start_body.hex(" "),
            "file_end": file_end_body.hex(" "),
            "end": end_body.hex(" "),
        },
    }


async def upload_file(
    client: MoniCardClient,
    *,
    path: Path,
    remote_name: str | None = None,
    file_type: int = FILE_TYPE_MONICARD_MEDIA,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    progress: ProgressCallback | None = None,
) -> dict[str, Any]:
    return await upload_bytes(
        client,
        data=path.read_bytes(),
        remote_name=remote_name or path.name,
        file_type=file_type,
        chunk_size=chunk_size,
        progress=progress,
    )
