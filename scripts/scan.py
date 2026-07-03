#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

import _bootstrap  # noqa: F401
from monicard.ble import dump_json, scan
from monicard.constants import TARGET_NAME


async def run() -> None:
    parser = argparse.ArgumentParser(description="Scan BLE advertisements and highlight MoniCard-0103.")
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--name", default=TARGET_NAME)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    devices = await scan(timeout=args.timeout)
    result = {
        "target_name": args.name,
        "count": len(devices),
        "target": [device for device in devices if device.get("name") == args.name],
        "devices": devices,
    }
    dump_json(result, args.out)


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
