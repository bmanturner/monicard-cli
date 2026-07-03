#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

import _bootstrap  # noqa: F401
from monicard.ble import dump_gatt, dump_json
from monicard.constants import TARGET_NAME


async def run() -> None:
    parser = argparse.ArgumentParser(description="Connect to MoniCard-0103 and dump GATT services/characteristics.")
    parser.add_argument("--name", default=TARGET_NAME)
    parser.add_argument("--address")
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--no-read", action="store_true", help="Skip characteristic reads.")
    parser.add_argument("--read-descriptors", action="store_true", help="Read descriptors. Off by default because Bleak/CoreBluetooth 3.0.2 hung on CCCD reads during probing.")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    result = await dump_gatt(
        name=args.name,
        address=args.address,
        timeout=args.timeout,
        read_values=not args.no_read,
        read_descriptors=args.read_descriptors,
    )
    dump_json(result, args.out)


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
