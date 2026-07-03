#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

import _bootstrap  # noqa: F401
from monicard.ble import dump_json, monitor_notifications
from monicard.constants import NOTIFIABLE_CHARACTERISTICS, TARGET_NAME


async def run() -> None:
    parser = argparse.ArgumentParser(description="Subscribe to MoniCard notifications without writing to the device.")
    parser.add_argument("--seconds", type=float, default=10.0)
    parser.add_argument("--name", default=TARGET_NAME)
    parser.add_argument("--address")
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--uuid", action="append", help="Characteristic UUID to monitor. Repeatable. Defaults to app and serial-data.")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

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


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
