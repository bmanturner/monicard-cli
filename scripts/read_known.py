#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

import _bootstrap  # noqa: F401
from monicard.ble import dump_json, read_known
from monicard.constants import TARGET_NAME


async def run() -> None:
    parser = argparse.ArgumentParser(description="Read the known MoniCard app and SiFli serial characteristics.")
    parser.add_argument("--name", default=TARGET_NAME)
    parser.add_argument("--address")
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    result = await read_known(name=args.name, address=args.address, timeout=args.timeout)
    dump_json(result, args.out)


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
