#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

import _bootstrap  # noqa: F401
from monicard.ble import dump_json, write_raw
from monicard.constants import KNOWN_CHARACTERISTICS, TARGET_NAME
from monicard.serial_protocol import parse_hex


async def run() -> None:
    parser = argparse.ArgumentParser(description="Write raw bytes to a MoniCard characteristic.")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--known", choices=sorted(KNOWN_CHARACTERISTICS), help="Known characteristic label.")
    target.add_argument("--uuid", help="Characteristic UUID.")
    payload = parser.add_mutually_exclusive_group(required=True)
    payload.add_argument("--hex", dest="hex_payload")
    payload.add_argument("--text")
    parser.add_argument("--name", default=TARGET_NAME)
    parser.add_argument("--address")
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--wait", type=float, default=2.0)
    parser.add_argument("--no-response", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--yes", action="store_true", help="Required safety acknowledgement: this writes to the BLE peripheral.")
    args = parser.parse_args()

    if not args.yes:
        raise SystemExit("Refusing to write without --yes")
    uuid = KNOWN_CHARACTERISTICS[args.known] if args.known else args.uuid
    data = parse_hex(args.hex_payload) if args.hex_payload is not None else args.text.encode()
    result = await write_raw(
        characteristic_uuid=uuid,
        data=data,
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
