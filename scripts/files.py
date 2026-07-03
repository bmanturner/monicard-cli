#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
from typing import Any

import _bootstrap  # noqa: F401
from monicard.ble import dump_json
from monicard.constants import TARGET_NAME
from monicard.operations import upload_file
from monicard.session import MoniCardClient, notification_summary
from monicard.watchface_protocol import FILE_TYPE_MONICARD_MEDIA, FileStatus, encode_abort


def add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--name", default=TARGET_NAME)
    parser.add_argument("--address")
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--max-write-size", type=int, default=512)
    parser.add_argument("--no-response", action="store_true", help="Use write-without-response for BLE writes.")
    parser.add_argument("--out", type=Path)


async def run() -> None:
    parser = argparse.ArgumentParser(description="Manage MoniCard WFPUSH2 file/media transfers.")
    sub = parser.add_subparsers(dest="command", required=True)

    upload_parser = sub.add_parser("upload", help="Upload a file, image, GIF, or video to the device.")
    add_common(upload_parser)
    upload_parser.add_argument("path", type=Path)
    upload_parser.add_argument("--remote-name", help="Filename sent to the device; defaults to local basename.")
    upload_parser.add_argument("--file-type", type=lambda text: int(text, 0), default=FILE_TYPE_MONICARD_MEDIA)
    upload_parser.add_argument("--chunk-size", type=int, default=10_240)
    upload_parser.add_argument("--yes", action="store_true", help="Required acknowledgement for uploading to the device.")

    abort_parser = sub.add_parser("abort", help="Send a WFPUSH2 abort command for a stuck transfer.")
    add_common(abort_parser)
    abort_parser.add_argument("--reason", type=lambda text: int(text, 0), default=int(FileStatus.USER_ABORT))
    abort_parser.add_argument("--yes", action="store_true", help="Required acknowledgement for sending abort.")

    args = parser.parse_args()
    if args.command in {"upload", "abort"} and not args.yes:
        raise SystemExit("Refusing to modify device file-transfer state without --yes")

    async with MoniCardClient(
        name=args.name,
        address=args.address,
        scan_timeout=args.timeout,
        max_write_size=args.max_write_size,
        response=not args.no_response,
    ) as client:
        if args.command == "upload":
            progress_log: list[dict[str, int]] = []

            def on_progress(done: int, total: int) -> None:
                progress_log.append({"done": done, "total": total})

            result: dict[str, Any] = await upload_file(
                client,
                path=args.path,
                remote_name=args.remote_name,
                file_type=args.file_type,
                chunk_size=args.chunk_size,
                progress=on_progress,
            )
            result["local_path"] = str(args.path)
            result["progress"] = progress_log
        elif args.command == "abort":
            packets = await client.send_category(0x04, encode_abort(args.reason))
            result = {"aborted": True, "reason": args.reason, "writes": len(packets)}
        else:
            raise AssertionError(args.command)

        result["target"] = client.target
        result["notifications"] = notification_summary(client.notifications)

    dump_json(result, args.out)


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
