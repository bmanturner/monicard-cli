#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json

import _bootstrap  # noqa: F401
from monicard.serial_protocol import decode_packet, parse_hex


def main() -> None:
    parser = argparse.ArgumentParser(description="Decode a SiFli BLE Serial Transfer packet from hex.")
    parser.add_argument("hex", help="Packet bytes, e.g. '1f 00 04 00 70 69 6e 67'.")
    parser.add_argument("--non-strict", action="store_true", help="Allow complete packet length mismatches.")
    args = parser.parse_args()
    packet = decode_packet(parse_hex(args.hex), strict=not args.non_strict)
    print(json.dumps(packet.to_dict(), indent=2))


if __name__ == "__main__":
    main()
