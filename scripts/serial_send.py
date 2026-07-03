#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

import _bootstrap  # noqa: F401
from monicard.ble import dump_json, parse_int, write_serial_packet
from monicard.constants import TARGET_NAME
from monicard.serial_protocol import parse_hex


async def run() -> None:
    parser = argparse.ArgumentParser(description="Write one SiFli BLE Serial Transfer complete packet to MoniCard serial-data.")
    parser.add_argument("--category", required=True, type=parse_int, help="Category ID, e.g. 0x1f or 1.")
    payload = parser.add_mutually_exclusive_group(required=True)
    payload.add_argument("--hex", dest="hex_payload", help="Payload bytes, e.g. '01 02 03'.")
    payload.add_argument("--text", help="UTF-8 payload text.")
    parser.add_argument("--name", default=TARGET_NAME)
    parser.add_argument("--address")
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--wait", type=float, default=2.0, help="Seconds to wait for notifications after writing.")
    parser.add_argument("--no-response", action="store_true", help="Use write-without-response.")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--yes", action="store_true", help="Required safety acknowledgement: this writes to the BLE peripheral.")
    args = parser.parse_args()

    if not args.yes:
        raise SystemExit("Refusing to write without --yes")
    data = parse_hex(args.hex_payload) if args.hex_payload is not None else args.text.encode()
    result = await write_serial_packet(
        category_id=args.category,
        payload=data,
        response=not args.no_response,
        wait_seconds=args.wait,
        name=args.name,
        address=args.address,
        timeout=args.timeout,
    )
    dump_json(result, args.out)


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
