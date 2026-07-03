#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

import _bootstrap  # noqa: F401
from monicard.ble import dump_json
from monicard.constants import TARGET_NAME
from monicard.operations import (
    read_carousel_seconds,
    read_device_settings,
    settings_to_dict,
    write_carousel_seconds,
    write_device_settings,
)
from monicard.session import MoniCardClient, notification_summary


def add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--name", default=TARGET_NAME)
    parser.add_argument("--address")
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--max-write-size", type=int, default=512)
    parser.add_argument("--no-response", action="store_true", help="Use write-without-response for BLE writes.")
    parser.add_argument("--out", type=Path)


def enabled_choice(value: str | None) -> bool | None:
    if value is None or value == "keep":
        return None
    if value == "on":
        return False
    if value == "off":
        return True
    raise argparse.ArgumentTypeError("expected on, off, or keep")


async def run() -> None:
    parser = argparse.ArgumentParser(description="Read and update MoniCard device settings.")
    sub = parser.add_subparsers(dest="command", required=True)

    read_parser = sub.add_parser("read", help="Read device boolean settings.")
    add_common(read_parser)

    write_parser = sub.add_parser("write", help="Update device boolean settings.")
    add_common(write_parser)
    for option in ("broadcast", "buzzer", "vibration", "light", "interest-sensing", "ambience-light"):
        write_parser.add_argument(f"--{option}", choices=("on", "off", "keep"), default="keep")
    write_parser.add_argument("--yes", action="store_true", help="Required acknowledgement for writing settings.")

    carousel_read_parser = sub.add_parser("carousel-read", help="Read media carousel interval in seconds.")
    add_common(carousel_read_parser)

    carousel_write_parser = sub.add_parser("carousel-write", help="Set media carousel interval in seconds; 0 disables it.")
    add_common(carousel_write_parser)
    carousel_write_parser.add_argument("seconds", type=int)
    carousel_write_parser.add_argument("--yes", action="store_true", help="Required acknowledgement for writing settings.")

    args = parser.parse_args()
    if args.command in {"write", "carousel-write"} and not args.yes:
        raise SystemExit("Refusing to modify device settings without --yes")

    async with MoniCardClient(
        name=args.name,
        address=args.address,
        scan_timeout=args.timeout,
        max_write_size=args.max_write_size,
        response=not args.no_response,
    ) as client:
        if args.command == "read":
            settings = await read_device_settings(client)
            result = {"settings": settings_to_dict(settings)}
        elif args.command == "write":
            settings = await write_device_settings(
                client,
                disable_broadcast=enabled_choice(args.broadcast),
                disable_buzzer=enabled_choice(args.buzzer),
                disable_vibration=enabled_choice(args.vibration),
                disable_light=enabled_choice(args.light),
                disable_interest_sensing=enabled_choice(args.interest_sensing),
                disable_ambience_light=enabled_choice(args.ambience_light),
            )
            result = {"settings": settings_to_dict(settings)}
        elif args.command == "carousel-read":
            result = {"seconds": await read_carousel_seconds(client)}
        elif args.command == "carousel-write":
            await write_carousel_seconds(client, args.seconds)
            result = {"seconds": max(0, min(args.seconds, 3600))}
        else:
            raise AssertionError(args.command)

        result["target"] = client.target
        result["notifications"] = notification_summary(client.notifications)

    dump_json(result, args.out)


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
