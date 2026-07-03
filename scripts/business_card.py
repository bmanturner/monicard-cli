#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

import _bootstrap  # noqa: F401
from monicard.ble import dump_json
from monicard.constants import TARGET_NAME
from monicard.operations import (
    delete_card_by_id,
    read_card_by_id,
    read_cards_count,
    read_device_card_info,
    sync_received_cards,
    write_device_card_info,
)
from monicard.session import MoniCardClient, notification_summary


def add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--name", default=TARGET_NAME)
    parser.add_argument("--address")
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--max-write-size", type=int, default=512)
    parser.add_argument("--no-response", action="store_true", help="Use write-without-response for BLE writes.")
    parser.add_argument("--out", type=Path)


async def run() -> None:
    parser = argparse.ArgumentParser(description="Read and update MoniCard business card data.")
    sub = parser.add_subparsers(dest="command", required=True)

    read_parser = sub.add_parser("read", help="Read this device's business card text.")
    add_common(read_parser)

    write_parser = sub.add_parser("write", help="Write this device's business card text.")
    add_common(write_parser)
    source = write_parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--text")
    source.add_argument("--file", type=Path)
    write_parser.add_argument("--yes", action="store_true", help="Required acknowledgement for writing device state.")

    count_parser = sub.add_parser("count", help="Read received-card count.")
    add_common(count_parser)

    list_parser = sub.add_parser("list", help="Read received cards from the device.")
    add_common(list_parser)

    read_received_parser = sub.add_parser("read-received", help="Read one received card by id.")
    add_common(read_received_parser)
    read_received_parser.add_argument("id", type=int)

    delete_parser = sub.add_parser("delete", help="Delete one received card by id.")
    add_common(delete_parser)
    delete_parser.add_argument("id", type=int)
    delete_parser.add_argument("--yes", action="store_true", help="Required acknowledgement for deleting device data.")

    args = parser.parse_args()

    if args.command in {"write", "delete"} and not args.yes:
        raise SystemExit("Refusing to modify device data without --yes")

    async with MoniCardClient(
        name=args.name,
        address=args.address,
        scan_timeout=args.timeout,
        max_write_size=args.max_write_size,
        response=not args.no_response,
    ) as client:
        if args.command == "read":
            result = {"card_text": await read_device_card_info(client)}
        elif args.command == "write":
            text = args.text if args.text is not None else args.file.read_text()
            await write_device_card_info(client, text)
            result = {"written_bytes": len(text.encode("utf-8")[:319])}
        elif args.command == "count":
            result = {"count": await read_cards_count(client)}
        elif args.command == "list":
            result = {"cards": await sync_received_cards(client)}
        elif args.command == "read-received":
            result = {"card": await read_card_by_id(client, args.id)}
        elif args.command == "delete":
            await delete_card_by_id(client, args.id)
            result = {"deleted_id": args.id}
        else:
            raise AssertionError(args.command)

        result["target"] = client.target
        result["notifications"] = notification_summary(client.notifications)

    dump_json(result, args.out)


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
