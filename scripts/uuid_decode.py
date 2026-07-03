#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json

import _bootstrap  # noqa: F401
from monicard.uuid_tools import ascii_prefix_from_reversed_uuid, reversed_uuid_bytes


def main() -> None:
    parser = argparse.ArgumentParser(description="Decode the ASCII prefix hidden in observed SiFli/CoreBluetooth UUIDs.")
    parser.add_argument("uuid", nargs="+")
    args = parser.parse_args()
    rows = []
    for uuid in args.uuid:
        rows.append({
            "uuid": uuid,
            "reversed_hex": reversed_uuid_bytes(uuid).hex(" "),
            "ascii_prefix": ascii_prefix_from_reversed_uuid(uuid),
        })
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
