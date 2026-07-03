#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

import _bootstrap  # noqa: F401
from bleak import BleakClient
from bleak.backends.characteristic import BleakGATTCharacteristic
from monicard.ble import bytes_hex, ascii_preview, dump_json, find_device, parse_int, now_iso
from monicard.constants import NOTIFIABLE_CHARACTERISTICS, SERIAL_DATA_CHARACTERISTIC_UUID, TARGET_NAME
from monicard.serial_protocol import PacketError, decode_packet, encode_packet


async def run() -> None:
    parser = argparse.ArgumentParser(description="Probe SiFli serial category IDs with empty complete packets.")
    parser.add_argument("--start", type=parse_int, default=0x00)
    parser.add_argument("--end", type=parse_int, default=0x3f, help="Inclusive end category.")
    parser.add_argument("--delay", type=float, default=0.15, help="Delay after each write.")
    parser.add_argument("--name", default=TARGET_NAME)
    parser.add_argument("--address")
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--yes", action="store_true", help="Required safety acknowledgement: this writes empty packets to the BLE peripheral.")
    args = parser.parse_args()

    if not args.yes:
        raise SystemExit("Refusing to write without --yes")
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
            write_entry = {"category_id": category, "category_hex": f"0x{category:02x}", "packet_hex": bytes_hex(packet)}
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

    result = {
        "target": {"address": device.address, "name": device.name},
        "range": {"start": args.start, "end": args.end},
        "writes": writes,
        "notifications": notifications,
    }
    dump_json(result, args.out)


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
