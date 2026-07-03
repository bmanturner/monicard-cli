from __future__ import annotations

import argparse
import asyncio
import json
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

from bleak import BleakClient
from bleak.backends.characteristic import BleakGATTCharacteristic

from .ble import (
    ascii_preview,
    bytes_hex,
    dump_gatt,
    dump_json,
    find_device,
    monitor_notifications,
    now_iso,
    parse_int,
    read_known,
    scan,
    write_raw,
    write_serial_packet,
)
from .constants import (
    KNOWN_CHARACTERISTICS,
    NOTIFIABLE_CHARACTERISTICS,
    SERIAL_CATEGORY_DFU,
    SERIAL_CATEGORY_MONICARD_CONTROL,
    SERIAL_CATEGORY_WATCHFACE_FILE,
    SERIAL_DATA_CHARACTERISTIC_UUID,
    TARGET_NAME,
)
from .control_protocol import CardCommand, ControlCommand
from .media import DEFAULT_MEDIA_SIZE, media_upload_guardrails, parse_media_size
from .operations import (
    delete_card_by_id,
    read_card_by_id,
    read_cards_count,
    read_carousel_seconds,
    read_device_card_info,
    read_device_settings,
    settings_to_dict,
    sync_received_cards,
    upload_file,
    write_carousel_seconds,
    write_device_card_info,
    write_device_settings,
)
from .serial_protocol import PacketError, decode_packet, encode_packet, parse_hex
from .session import MoniCardClient, notification_summary
from .uuid_tools import ascii_prefix_from_reversed_uuid, reversed_uuid_bytes
from .watchface_protocol import (
    DEFAULT_CHUNK_SIZE,
    FILE_TYPE_CUSTOMIZED,
    FILE_TYPE_MONICARD_MEDIA,
    FileCommand,
    FileStatus,
    encode_abort,
)

HandlerResult = Awaitable[None] | None
Handler = Callable[[argparse.Namespace], HandlerResult]


def _add_out(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--out", type=Path, help="Write the JSON result to this path as well as stdout.")


def _add_ble_target(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--name", default=TARGET_NAME, help="BLE local name to find when --address is omitted.")
    parser.add_argument("--address", help="BLE address/identifier to connect to.")
    parser.add_argument("--timeout", type=float, default=10.0, help="BLE scan timeout in seconds.")


def _add_session_target(parser: argparse.ArgumentParser) -> None:
    _add_ble_target(parser)
    parser.add_argument("--max-write-size", type=int, default=512, help="Maximum serial packet write size before fragmentation.")
    parser.add_argument("--no-response", action="store_true", help="Use write-without-response for BLE writes.")


def _add_yes(parser: argparse.ArgumentParser, help_text: str = "Required acknowledgement for modifying device state.") -> None:
    parser.add_argument("--yes", action="store_true", help=help_text)


def _add_hex_or_text(parser: argparse.ArgumentParser, *, required: bool = True) -> None:
    payload = parser.add_mutually_exclusive_group(required=required)
    payload.add_argument("--hex", dest="hex_payload", help="Payload bytes, e.g. '01 02 03'.")
    payload.add_argument("--text", help="UTF-8 payload text.")


def _require_yes(args: argparse.Namespace, message: str) -> None:
    if not getattr(args, "yes", False):
        raise SystemExit(message)


def _payload_from_args(args: argparse.Namespace) -> bytes:
    if getattr(args, "hex_payload", None) is not None:
        return parse_hex(args.hex_payload)
    return getattr(args, "text").encode()


def _settings_disabled_choice(value: str | None) -> bool | None:
    if value is None or value == "keep":
        return None
    if value == "on":
        return False
    if value == "off":
        return True
    raise argparse.ArgumentTypeError("expected on, off, or keep")


def _media_size_arg(text: str) -> tuple[int, int]:
    try:
        return parse_media_size(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _make_client(args: argparse.Namespace) -> MoniCardClient:
    return MoniCardClient(
        name=args.name,
        address=args.address,
        scan_timeout=args.timeout,
        max_write_size=args.max_write_size,
        response=not args.no_response,
    )


def _capabilities_payload() -> dict[str, Any]:
    return {
        "target_name": TARGET_NAME,
        "known_characteristics": KNOWN_CHARACTERISTICS,
        "notifiable_characteristics": NOTIFIABLE_CHARACTERISTICS,
        "serial_categories": {
            "dfu": f"0x{SERIAL_CATEGORY_DFU:02x}",
            "watchface_file": f"0x{SERIAL_CATEGORY_WATCHFACE_FILE:02x}",
            "monicard_control": f"0x{SERIAL_CATEGORY_MONICARD_CONTROL:02x}",
        },
        "control_commands": {name.lower(): int(command) for name, command in CardCommand.__members__.items()}
        | {name.lower(): int(command) for name, command in ControlCommand.__members__.items()},
        "file_commands": {name.lower(): int(command) for name, command in FileCommand.__members__.items()},
        "file_types": {
            "monicard_media": FILE_TYPE_MONICARD_MEDIA,
            "customized": FILE_TYPE_CUSTOMIZED,
        },
        "media_guardrails": {
            "default_display_size": f"{DEFAULT_MEDIA_SIZE[0]}x{DEFAULT_MEDIA_SIZE[1]}",
            "default_behavior": "warn",
            "strict_flag": "--strict-media-size",
            "bypass_flag": "--no-media-check",
        },
        "commands": {
            "top-level": ["discover", "info", "capabilities"],
            "ble": ["scan", "gatt-dump", "read-known", "monitor"],
            "business-card": ["read", "write", "count", "list", "read-received", "delete"],
            "settings": ["read", "write", "carousel-read", "carousel-write"],
            "carousel": ["read", "write"],
            "files": ["upload", "abort"],
            "serial": ["decode", "send", "probe-categories"],
            "raw": ["write"],
            "uuid": ["decode"],
        },
        "protocol_notes": [
            "SET_TAGS/RESP_TAGS are known enum values, but no payload contract was found in MoniCard Web; use serial send for deliberate low-level experiments.",
            "PHOTO_PREVIEW_DATA/PHOTO_PREVIEW_DATA_RESPONSE are known enum values, but no safe end-to-end workflow was found for this device.",
            "WFPUSH2 exposes upload/abort in the discovered firmware/API; no generic file list/delete command was found.",
            "Media upload checks PNG/JPEG/GIF dimensions and warns unless --strict-media-size is used.",
            "LOSE_CHECK_REQUEST is handled automatically by MoniCardClient during uploads.",
        ],
    }


def handle_info(args: argparse.Namespace) -> None:
    dump_json(_capabilities_payload(), args.out)


async def handle_ble_scan(args: argparse.Namespace) -> None:
    devices = await scan(timeout=args.timeout)
    target = [device for device in devices if device.get("name") == args.name]
    payload: dict[str, Any] = {
        "target_name": args.name,
        "count": len(devices),
        "target": target,
        "next_steps": [
            "Use target[0].address as --address for later commands when a target is found.",
            "Run `monicard info` for service, characteristic, category, and command identifiers.",
        ],
    }
    if getattr(args, "include_all", False):
        payload["devices"] = devices
    dump_json(payload, args.out)


async def handle_ble_gatt_dump(args: argparse.Namespace) -> None:
    dump_json(
        await dump_gatt(
            name=args.name,
            address=args.address,
            timeout=args.timeout,
            read_values=not args.no_read,
            read_descriptors=args.read_descriptors,
        ),
        args.out,
    )


async def handle_ble_read_known(args: argparse.Namespace) -> None:
    dump_json(await read_known(name=args.name, address=args.address, timeout=args.timeout), args.out)


async def handle_ble_monitor(args: argparse.Namespace) -> None:
    def print_event(event: dict[str, object]) -> None:
        print(json.dumps(event, ensure_ascii=False))

    events = await monitor_notifications(
        seconds=args.seconds,
        name=args.name,
        address=args.address,
        timeout=args.timeout,
        uuids=args.uuid or list(NOTIFIABLE_CHARACTERISTICS.values()),
        callback=print_event,
    )
    dump_json({"count": len(events), "events": events}, args.out)


async def handle_card_read(args: argparse.Namespace) -> None:
    async with _make_client(args) as client:
        result: dict[str, Any] = {"card_text": await read_device_card_info(client)}
        result.update(client.diagnostics())
    dump_json(result, args.out)


async def handle_card_write(args: argparse.Namespace) -> None:
    _require_yes(args, "Refusing to modify device card data without --yes")
    text = args.text if args.text is not None else args.file.read_text()
    async with _make_client(args) as client:
        await write_device_card_info(client, text)
        result: dict[str, Any] = {"written_bytes": len(text.encode("utf-8")[:319])}
        result.update(client.diagnostics())
    dump_json(result, args.out)


async def handle_card_count(args: argparse.Namespace) -> None:
    async with _make_client(args) as client:
        result: dict[str, Any] = {"count": await read_cards_count(client)}
        result.update(client.diagnostics())
    dump_json(result, args.out)


async def handle_card_list(args: argparse.Namespace) -> None:
    async with _make_client(args) as client:
        result: dict[str, Any] = {"cards": await sync_received_cards(client)}
        result.update(client.diagnostics())
    dump_json(result, args.out)


async def handle_card_read_received(args: argparse.Namespace) -> None:
    async with _make_client(args) as client:
        result: dict[str, Any] = {"card": await read_card_by_id(client, args.id)}
        result.update(client.diagnostics())
    dump_json(result, args.out)


async def handle_card_delete(args: argparse.Namespace) -> None:
    _require_yes(args, "Refusing to delete received-card data without --yes")
    async with _make_client(args) as client:
        await delete_card_by_id(client, args.id)
        result: dict[str, Any] = {"deleted_id": args.id}
        result.update(client.diagnostics())
    dump_json(result, args.out)


async def handle_settings_read(args: argparse.Namespace) -> None:
    async with _make_client(args) as client:
        result: dict[str, Any] = {"settings": settings_to_dict(await read_device_settings(client))}
        result.update(client.diagnostics())
    dump_json(result, args.out)


async def handle_settings_write(args: argparse.Namespace) -> None:
    _require_yes(args, "Refusing to modify device settings without --yes")
    async with _make_client(args) as client:
        settings = await write_device_settings(
            client,
            disable_broadcast=_settings_disabled_choice(args.broadcast),
            disable_buzzer=_settings_disabled_choice(args.buzzer),
            disable_vibration=_settings_disabled_choice(args.vibration),
            disable_light=_settings_disabled_choice(args.light),
            disable_interest_sensing=_settings_disabled_choice(args.interest_sensing),
            disable_ambience_light=_settings_disabled_choice(args.ambience_light),
        )
        result: dict[str, Any] = {"settings": settings_to_dict(settings)}
        result.update(client.diagnostics())
    dump_json(result, args.out)


async def handle_carousel_read(args: argparse.Namespace) -> None:
    async with _make_client(args) as client:
        result: dict[str, Any] = {"seconds": await read_carousel_seconds(client)}
        result.update(client.diagnostics())
    dump_json(result, args.out)


async def handle_carousel_write(args: argparse.Namespace) -> None:
    _require_yes(args, "Refusing to modify carousel settings without --yes")
    async with _make_client(args) as client:
        await write_carousel_seconds(client, args.seconds)
        result: dict[str, Any] = {"seconds": max(0, min(args.seconds, 3600))}
        result.update(client.diagnostics())
    dump_json(result, args.out)


async def handle_file_upload(args: argparse.Namespace) -> None:
    _require_yes(args, "Refusing to modify device file-transfer state without --yes")
    try:
        guardrails = media_upload_guardrails(
            args.path,
            expected_size=args.media_size,
            strict=args.strict_media_size,
            enabled=not args.no_media_check,
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    async with _make_client(args) as client:
        progress_log: list[dict[str, int]] = []

        def on_progress(done: int, total: int) -> None:
            progress_log.append({"done": done, "total": total})

        result: dict[str, Any] = await upload_file(
            client,
            path=args.path,
            remote_name=args.remote_name,
            file_type=args.file_type,
            chunk_size=args.chunk_size,
            progress=on_progress,
        )
        result["local_name"] = args.path.name
        result["progress"] = progress_log
        media_metadata = guardrails.metadata_dict()
        if media_metadata is not None:
            result["media"] = media_metadata
        if guardrails.warnings:
            result["warnings"] = list(guardrails.warnings)
        result.update(client.diagnostics())
    dump_json(result, args.out)


async def handle_file_abort(args: argparse.Namespace) -> None:
    _require_yes(args, "Refusing to modify device file-transfer state without --yes")
    async with _make_client(args) as client:
        packets = await client.send_category(SERIAL_CATEGORY_WATCHFACE_FILE, encode_abort(args.reason))
        result: dict[str, Any] = {"aborted": True, "reason": args.reason, "writes": len(packets)}
        result.update(client.diagnostics())
    dump_json(result, args.out)


def handle_serial_decode(args: argparse.Namespace) -> None:
    packet = decode_packet(parse_hex(args.hex), strict=not args.non_strict)
    dump_json(packet.to_dict(), args.out)


async def handle_serial_send(args: argparse.Namespace) -> None:
    _require_yes(args, "Refusing to write a serial packet without --yes")
    result = await write_serial_packet(
        category_id=args.category,
        payload=_payload_from_args(args),
        response=not args.no_response,
        wait_seconds=args.wait,
        name=args.name,
        address=args.address,
        timeout=args.timeout,
    )
    dump_json(result, args.out)


async def handle_serial_probe_categories(args: argparse.Namespace) -> None:
    _require_yes(args, "Refusing to probe serial categories without --yes")
    if not 0 <= args.start <= args.end <= 0xFF:
        raise SystemExit("category range must satisfy 0 <= start <= end <= 0xff")

    device = await find_device(name=args.name, address=args.address, timeout=args.timeout)
    notifications: list[dict[str, object]] = []
    writes: list[dict[str, object]] = []

    async with BleakClient(device, timeout=30) as client:
        def on_notify(sender: BleakGATTCharacteristic, payload: bytearray) -> None:
            event: dict[str, object] = {
                "time": now_iso(),
                "handle": sender.handle,
                "uuid": sender.uuid,
                "len": len(payload),
                "hex": bytes_hex(payload),
                "ascii": ascii_preview(payload),
            }
            if sender.uuid == SERIAL_DATA_CHARACTERISTIC_UUID:
                try:
                    event["serial_packet"] = decode_packet(payload, strict=False).to_dict()
                except PacketError as exc:
                    event["serial_packet_error"] = str(exc)
            notifications.append(event)
            print(json.dumps({"notification": event}, ensure_ascii=False))

        started: list[str] = []
        for uuid in NOTIFIABLE_CHARACTERISTICS.values():
            try:
                await client.start_notify(uuid, on_notify)
                started.append(uuid)
            except Exception as exc:
                print(json.dumps({"notify_start_error": {"uuid": uuid, "error": f"{type(exc).__name__}: {exc}"}}))

        for category in range(args.start, args.end + 1):
            packet = encode_packet(category, b"")
            write_entry: dict[str, object] = {
                "category_id": category,
                "category_hex": f"0x{category:02x}",
                "packet_hex": bytes_hex(packet),
            }
            try:
                await client.write_gatt_char(SERIAL_DATA_CHARACTERISTIC_UUID, packet, response=True)
                write_entry["ok"] = True
            except Exception as exc:
                write_entry["ok"] = False
                write_entry["error"] = f"{type(exc).__name__}: {exc}"
            writes.append(write_entry)
            print(json.dumps({"write": write_entry}))
            await asyncio.sleep(args.delay)

        for uuid in started:
            await client.stop_notify(uuid)

    dump_json(
        {
            "target": {"address": device.address, "name": device.name},
            "range": {"start": args.start, "end": args.end},
            "writes": writes,
            "notifications": notifications,
        },
        args.out,
    )


async def handle_raw_write(args: argparse.Namespace) -> None:
    _require_yes(args, "Refusing to write raw characteristic bytes without --yes")
    uuid = KNOWN_CHARACTERISTICS[args.known] if args.known else args.uuid
    result = await write_raw(
        characteristic_uuid=uuid,
        data=_payload_from_args(args),
        response=not args.no_response,
        wait_seconds=args.wait,
        name=args.name,
        address=args.address,
        timeout=args.timeout,
    )
    dump_json(result, args.out)


def handle_uuid_decode(args: argparse.Namespace) -> None:
    rows = [
        {
            "uuid": uuid,
            "reversed_hex": reversed_uuid_bytes(uuid).hex(" "),
            "ascii_prefix": ascii_prefix_from_reversed_uuid(uuid),
        }
        for uuid in args.uuid
    ]
    dump_json(rows, args.out)


def _set_handler(parser: argparse.ArgumentParser, handler: Handler) -> argparse.ArgumentParser:
    parser.set_defaults(handler=handler)
    return parser


def _add_card_commands(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    card = subparsers.add_parser("business-card", aliases=["card"], help="Manage this device's card and received cards.")
    card_sub = card.add_subparsers(dest="card_command", required=True)

    read_parser = _set_handler(card_sub.add_parser("read", help="Read this device's business-card text."), handle_card_read)
    _add_session_target(read_parser)
    _add_out(read_parser)

    write_parser = _set_handler(card_sub.add_parser("write", help="Write this device's business-card text."), handle_card_write)
    _add_session_target(write_parser)
    source = write_parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--text")
    source.add_argument("--file", type=Path)
    _add_out(write_parser)
    _add_yes(write_parser)

    count_parser = _set_handler(card_sub.add_parser("count", help="Read received-card count."), handle_card_count)
    _add_session_target(count_parser)
    _add_out(count_parser)

    list_parser = _set_handler(card_sub.add_parser("list", help="Read received cards from the device."), handle_card_list)
    _add_session_target(list_parser)
    _add_out(list_parser)

    read_received_parser = _set_handler(card_sub.add_parser("read-received", help="Read one received card by id."), handle_card_read_received)
    _add_session_target(read_received_parser)
    read_received_parser.add_argument("id", type=int)
    _add_out(read_received_parser)

    delete_parser = _set_handler(card_sub.add_parser("delete", help="Delete one received card by id."), handle_card_delete)
    _add_session_target(delete_parser)
    delete_parser.add_argument("id", type=int)
    _add_out(delete_parser)
    _add_yes(delete_parser)


def _add_settings_commands(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    settings = subparsers.add_parser("settings", help="Manage boolean device settings.")
    settings_sub = settings.add_subparsers(dest="settings_command", required=True)

    read_parser = _set_handler(settings_sub.add_parser("read", help="Read device boolean settings."), handle_settings_read)
    _add_session_target(read_parser)
    _add_out(read_parser)

    write_parser = _set_handler(settings_sub.add_parser("write", help="Update device boolean settings."), handle_settings_write)
    _add_session_target(write_parser)
    for option in ("broadcast", "buzzer", "vibration", "light", "interest-sensing", "ambience-light"):
        write_parser.add_argument(f"--{option}", choices=("on", "off", "keep"), default="keep")
    _add_out(write_parser)
    _add_yes(write_parser)

    carousel_read_parser = _set_handler(settings_sub.add_parser("carousel-read", help="Alias for `monicard carousel read`."), handle_carousel_read)
    _add_session_target(carousel_read_parser)
    _add_out(carousel_read_parser)

    carousel_write_parser = _set_handler(settings_sub.add_parser("carousel-write", help="Alias for `monicard carousel write`."), handle_carousel_write)
    _add_session_target(carousel_write_parser)
    carousel_write_parser.add_argument("seconds", type=int)
    _add_out(carousel_write_parser)
    _add_yes(carousel_write_parser)


def _add_carousel_commands(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    carousel = subparsers.add_parser("carousel", help="Manage the media carousel interval.")
    carousel_sub = carousel.add_subparsers(dest="carousel_command", required=True)

    read_parser = _set_handler(carousel_sub.add_parser("read", help="Read media carousel interval in seconds."), handle_carousel_read)
    _add_session_target(read_parser)
    _add_out(read_parser)

    write_parser = _set_handler(carousel_sub.add_parser("write", help="Set media carousel interval in seconds; 0 disables it."), handle_carousel_write)
    _add_session_target(write_parser)
    write_parser.add_argument("seconds", type=int)
    _add_out(write_parser)
    _add_yes(write_parser)


def _add_file_commands(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    files = subparsers.add_parser("files", aliases=["file"], help="Manage WFPUSH2 file/media transfers.")
    files_sub = files.add_subparsers(dest="files_command", required=True)

    upload_parser = _set_handler(files_sub.add_parser("upload", help="Upload a file, image, GIF, or video to the device."), handle_file_upload)
    _add_session_target(upload_parser)
    upload_parser.add_argument("path", type=Path)
    upload_parser.add_argument("--remote-name", help="Filename sent to the device; defaults to local basename.")
    upload_parser.add_argument("--file-type", type=parse_int, default=FILE_TYPE_MONICARD_MEDIA)
    upload_parser.add_argument("--chunk-size", type=int, default=DEFAULT_CHUNK_SIZE)
    upload_parser.add_argument("--media-size", type=_media_size_arg, default=DEFAULT_MEDIA_SIZE, metavar="WIDTHxHEIGHT", help="Expected display media size for warnings/strict checks; default 240x320.")
    upload_parser.add_argument("--strict-media-size", action="store_true", help="Refuse detected images/GIFs that are not --media-size.")
    upload_parser.add_argument("--no-media-check", action="store_true", help="Skip image/GIF/video media guardrails.")
    _add_out(upload_parser)
    _add_yes(upload_parser, "Required acknowledgement for uploading to the device.")

    abort_parser = _set_handler(files_sub.add_parser("abort", help="Send a WFPUSH2 abort command for a stuck transfer."), handle_file_abort)
    _add_session_target(abort_parser)
    abort_parser.add_argument("--reason", type=parse_int, default=int(FileStatus.USER_ABORT))
    _add_out(abort_parser)
    _add_yes(abort_parser, "Required acknowledgement for sending abort.")


def _add_ble_commands(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    ble = subparsers.add_parser("ble", help="Scan, inspect, and monitor BLE state.")
    ble_sub = ble.add_subparsers(dest="ble_command", required=True)

    scan_parser = _set_handler(ble_sub.add_parser("scan", help="Scan BLE advertisements."), handle_ble_scan)
    scan_parser.add_argument("--timeout", type=float, default=10.0)
    scan_parser.add_argument("--name", default=TARGET_NAME)
    scan_parser.add_argument("--include-all", action="store_true", help="Include all nearby BLE devices in the JSON output.")
    _add_out(scan_parser)

    gatt_parser = _set_handler(ble_sub.add_parser("gatt-dump", aliases=["gatt"], help="Dump GATT services/characteristics."), handle_ble_gatt_dump)
    _add_ble_target(gatt_parser)
    gatt_parser.add_argument("--no-read", action="store_true", help="Skip characteristic reads.")
    gatt_parser.add_argument("--read-descriptors", action="store_true", help="Read descriptors; disabled by default because some stacks hang on CCCD reads.")
    _add_out(gatt_parser)

    known_parser = _set_handler(ble_sub.add_parser("read-known", help="Read known MoniCard characteristics."), handle_ble_read_known)
    _add_ble_target(known_parser)
    _add_out(known_parser)

    monitor_parser = _set_handler(ble_sub.add_parser("monitor", help="Subscribe to notifications without writing."), handle_ble_monitor)
    monitor_parser.add_argument("--seconds", type=float, default=10.0)
    _add_ble_target(monitor_parser)
    monitor_parser.add_argument("--uuid", action="append", help="Characteristic UUID to monitor. Repeatable. Defaults to app and serial-data.")
    _add_out(monitor_parser)


def _add_serial_commands(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    serial = subparsers.add_parser("serial", help="Decode, send, and probe SiFli serial packets.")
    serial_sub = serial.add_subparsers(dest="serial_command", required=True)

    decode_parser = _set_handler(serial_sub.add_parser("decode", help="Decode a SiFli serial packet from hex."), handle_serial_decode)
    decode_parser.add_argument("hex", help="Packet bytes, e.g. '1f 00 04 00 70 69 6e 67'.")
    decode_parser.add_argument("--non-strict", action="store_true", help="Allow complete-packet length mismatches.")
    _add_out(decode_parser)

    send_parser = _set_handler(serial_sub.add_parser("send", help="Write one complete serial packet to serial-data."), handle_serial_send)
    send_parser.add_argument("--category", required=True, type=parse_int, help="Category ID, e.g. 0x1f or 1.")
    _add_hex_or_text(send_parser)
    _add_ble_target(send_parser)
    send_parser.add_argument("--wait", type=float, default=2.0, help="Seconds to wait for notifications after writing.")
    send_parser.add_argument("--no-response", action="store_true", help="Use write-without-response.")
    _add_out(send_parser)
    _add_yes(send_parser, "Required safety acknowledgement: this writes to the BLE peripheral.")

    probe_parser = _set_handler(serial_sub.add_parser("probe-categories", help="Probe serial category IDs with empty complete packets."), handle_serial_probe_categories)
    probe_parser.add_argument("--start", type=parse_int, default=0x00)
    probe_parser.add_argument("--end", type=parse_int, default=0x3F, help="Inclusive end category.")
    probe_parser.add_argument("--delay", type=float, default=0.15, help="Delay after each write.")
    _add_ble_target(probe_parser)
    _add_out(probe_parser)
    _add_yes(probe_parser, "Required safety acknowledgement: this writes empty packets to the BLE peripheral.")


def _add_raw_commands(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    raw = subparsers.add_parser("raw", help="Write raw bytes to a BLE characteristic.")
    raw_sub = raw.add_subparsers(dest="raw_command", required=True)

    write_parser = _set_handler(raw_sub.add_parser("write", help="Write raw bytes to a characteristic."), handle_raw_write)
    target = write_parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--known", choices=sorted(KNOWN_CHARACTERISTICS), help="Known characteristic label.")
    target.add_argument("--uuid", help="Characteristic UUID.")
    _add_hex_or_text(write_parser)
    _add_ble_target(write_parser)
    write_parser.add_argument("--wait", type=float, default=2.0)
    write_parser.add_argument("--no-response", action="store_true")
    _add_out(write_parser)
    _add_yes(write_parser, "Required safety acknowledgement: this writes to the BLE peripheral.")


def _add_uuid_commands(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    uuid = subparsers.add_parser("uuid", help="Decode observed SiFli/CoreBluetooth UUIDs.")
    uuid_sub = uuid.add_subparsers(dest="uuid_command", required=True)

    decode_parser = _set_handler(uuid_sub.add_parser("decode", help="Decode the ASCII prefix hidden in UUID bytes."), handle_uuid_decode)
    decode_parser.add_argument("uuid", nargs="+")
    _add_out(decode_parser)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="monicard",
        description="Uniform CLI for MoniCard BLE discovery, control, settings, and file transfer.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    info_parser = _set_handler(subparsers.add_parser("info", aliases=["capabilities"], help="Show supported commands, protocol IDs, and known limits."), handle_info)
    _add_out(info_parser)
    discover_parser = _set_handler(subparsers.add_parser("discover", help="Scan for MoniCard devices and show identifiers for later commands."), handle_ble_scan)
    discover_parser.add_argument("--timeout", type=float, default=10.0)
    discover_parser.add_argument("--name", default=TARGET_NAME)
    discover_parser.add_argument("--include-all", action="store_true", help="Include all nearby BLE devices in the JSON output.")
    _add_out(discover_parser)


    _add_ble_commands(subparsers)
    _add_card_commands(subparsers)
    _add_settings_commands(subparsers)
    _add_carousel_commands(subparsers)
    _add_file_commands(subparsers)
    _add_serial_commands(subparsers)
    _add_raw_commands(subparsers)
    _add_uuid_commands(subparsers)
    return parser


def run(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result = args.handler(args)
    if result is not None:
        asyncio.run(result)
    return 0


def main(argv: Sequence[str] | None = None) -> None:
    raise SystemExit(run(argv))
