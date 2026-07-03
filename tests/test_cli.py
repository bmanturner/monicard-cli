import io
import json
import runpy
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch


_STUBBED_BLEAK = False

try:
    import bleak  # noqa: F401
except ModuleNotFoundError:
    bleak_module = types.ModuleType("bleak")
    backends_module = types.ModuleType("bleak.backends")
    characteristic_module = types.ModuleType("bleak.backends.characteristic")
    device_module = types.ModuleType("bleak.backends.device")

    class BleakClient:
        pass

    class BleakScanner:
        pass

    class BleakGATTCharacteristic:
        pass

    class BLEDevice:
        pass

    bleak_module.BleakClient = BleakClient
    bleak_module.BleakScanner = BleakScanner
    characteristic_module.BleakGATTCharacteristic = BleakGATTCharacteristic
    device_module.BLEDevice = BLEDevice
    sys.modules["bleak"] = bleak_module
    sys.modules["bleak.backends"] = backends_module
    sys.modules["bleak.backends.characteristic"] = characteristic_module
    sys.modules["bleak.backends.device"] = device_module
    _STUBBED_BLEAK = True

from monicard import cli


def write_png(path: Path, width: int, height: int) -> None:
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + b"\x00\x00\x00\rIHDR"
        + width.to_bytes(4, "big")
        + height.to_bytes(4, "big")
        + b"\x08\x02\x00\x00\x00"
    )


class FakeClient:
    def __init__(self) -> None:
        self.entered = False
        self.exited = False

    async def __aenter__(self):
        self.entered = True
        return self

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        self.exited = True

    def diagnostics(self) -> dict[str, object]:
        return {
            "target": {"name": "fake-card", "address": "AA:BB"},
            "notifications": [{"category_hex": "0x1f", "payload_ascii": "ok"}],
        }


class CliTests(unittest.TestCase):
    def run_cli_json(self, argv: list[str]) -> dict[str, object]:
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            exit_code = cli.run(argv)
        self.assertEqual(exit_code, 0)
        return json.loads(stdout.getvalue())

    def test_info_and_capabilities_report_safe_command_surface_and_limitations(self) -> None:
        info = self.run_cli_json(["info"])
        capabilities = self.run_cli_json(["capabilities"])

        self.assertEqual(capabilities, info)
        self.assertNotIn("safe_cli", info)
        self.assertEqual(info["commands"]["top-level"], ["discover", "info", "capabilities"])
        self.assertEqual(info["commands"]["ble"], ["scan", "gatt-dump", "read-known", "monitor"])
        self.assertEqual(
            info["commands"]["business-card"],
            ["read", "write", "count", "list", "read-received", "delete"],
        )
        self.assertEqual(info["commands"]["settings"], ["read", "write", "carousel-read", "carousel-write"])
        self.assertEqual(info["commands"]["carousel"], ["read", "write"])
        self.assertEqual(info["commands"]["files"], ["upload", "abort"])
        self.assertEqual(info["commands"]["serial"], ["decode", "send", "probe-categories"])
        self.assertEqual(info["commands"]["raw"], ["write"])
        self.assertEqual(info["commands"]["uuid"], ["decode"])
        notes = "\n".join(info["protocol_notes"])
        self.assertIn("no payload contract was found", notes)
        self.assertIn("no safe end-to-end workflow was found", notes)
        self.assertIn("no generic file list/delete command was found", notes)
        self.assertIn("LOSE_CHECK_REQUEST is handled automatically", notes)

    def test_package_entrypoint_decodes_serial_packet_without_ble(self) -> None:
        stdout = io.StringIO()
        argv = ["monicard", "serial", "decode", "1f 00 04 00 70 69 6e 67"]

        with patch.object(sys, "argv", argv), redirect_stdout(stdout), self.assertRaises(SystemExit) as raised:
            runpy.run_module("monicard.__main__", run_name="__main__", alter_sys=True)

        self.assertEqual(raised.exception.code, 0)
        packet = json.loads(stdout.getvalue())
        self.assertEqual(packet["category_id"], 0x1F)
        self.assertEqual(packet["category_hex"], "0x1f")
        self.assertEqual(packet["flag"], 0)
        self.assertEqual(packet["flag_name"], "complete")
        self.assertEqual(packet["declared_length"], 4)
        self.assertEqual(packet["payload_len"], 4)
        self.assertEqual(packet["payload_hex"], "70 69 6e 67")
        self.assertEqual(packet["payload_ascii"], "ping")
        self.assertEqual(packet["raw_hex"], "1f 00 04 00 70 69 6e 67")

    def test_discover_and_ble_scan_report_next_steps_and_name_matches_without_ble(self) -> None:
        devices = [
            {"name": "Other", "address": "00:00"},
            {"name": "Wrist Card", "address": "AA:BB"},
            {"name": "Wrist Card", "address": "CC:DD"},
        ]
        cases = (
            ("discover", ["discover", "--name", "Wrist Card", "--timeout", "1.25"]),
            ("ble scan", ["ble", "scan", "--name", "Wrist Card", "--timeout", "1.25"]),
        )

        for name, argv in cases:
            with self.subTest(name=name):
                scan = AsyncMock(return_value=devices)
                with patch.object(cli, "scan", scan):
                    result = self.run_cli_json(argv)

                scan.assert_awaited_once_with(timeout=1.25)
                self.assertEqual(result["target_name"], "Wrist Card")
                self.assertEqual(result["count"], 3)
                self.assertEqual(
                    result["target"],
                    [
                        {"name": "Wrist Card", "address": "AA:BB"},
                        {"name": "Wrist Card", "address": "CC:DD"},
                    ],
                )
                self.assertNotIn("devices", result)
                self.assertEqual(
                    result["next_steps"],
                    [
                        "Use target[0].address as --address for later commands when a target is found.",
                        "Run `monicard info` for service, characteristic, category, and command identifiers.",
                    ],
                )

    def test_discover_and_ble_scan_include_all_reports_devices_without_ble(self) -> None:
        devices = [
            {"name": "Other", "address": "00:00"},
            {"name": "Wrist Card", "address": "AA:BB"},
            {"name": "Wrist Card", "address": "CC:DD"},
        ]
        cases = (
            ("discover", ["discover", "--name", "Wrist Card", "--timeout", "1.25", "--include-all"]),
            ("ble scan", ["ble", "scan", "--name", "Wrist Card", "--timeout", "1.25", "--include-all"]),
        )

        for name, argv in cases:
            with self.subTest(name=name):
                scan = AsyncMock(return_value=devices)
                with patch.object(cli, "scan", scan):
                    result = self.run_cli_json(argv)

                scan.assert_awaited_once_with(timeout=1.25)
                self.assertEqual(result["devices"], devices)

    def test_parser_accepts_main_command_groups_and_card_alias(self) -> None:
        parser = cli.build_parser()
        cases = (
            ("discover", ["discover"], "discover"),
            ("info", ["info"], "info"),
            ("capabilities alias", ["capabilities"], "capabilities"),
            ("card alias", ["card", "read"], "card"),
            ("settings", ["settings", "read"], "settings"),
            ("carousel", ["carousel", "read"], "carousel"),
            ("files", ["files", "abort"], "files"),
            ("ble", ["ble", "scan"], "ble"),
            ("serial", ["serial", "decode", "1f 00 00 00"], "serial"),
            ("raw", ["raw", "write", "--uuid", "test-uuid", "--hex", "01"], "raw"),
            ("uuid", ["uuid", "decode", "00000000-0000-0070-7061-5f696c666973"], "uuid"),
        )

        for name, argv, expected_command in cases:
            with self.subTest(name=name):
                args = parser.parse_args(argv)
                self.assertEqual(args.command, expected_command)
                self.assertTrue(callable(args.handler))

    def test_mutating_commands_require_yes_before_constructing_ble_boundaries(self) -> None:
        mutating_commands = (
            ("card write", ["card", "write", "--text", "hello"]),
            ("card delete", ["card", "delete", "7"]),
            ("settings write", ["settings", "write", "--broadcast", "off"]),
            ("carousel write", ["carousel", "write", "30"]),
            ("file upload", ["files", "upload", "/tmp/missing.bin"]),
            ("file abort", ["files", "abort"]),
            ("serial send", ["serial", "send", "--category", "0x1f", "--text", "ping"]),
            ("serial probe", ["serial", "probe-categories", "--start", "0x01", "--end", "0x01"]),
            ("raw write", ["raw", "write", "--uuid", "test-uuid", "--hex", "01"]),
        )

        make_client = Mock(side_effect=AssertionError("BLE client should not be constructed without --yes"))
        write_serial_packet = AsyncMock(side_effect=AssertionError("serial write should not run without --yes"))
        write_raw = AsyncMock(side_effect=AssertionError("raw write should not run without --yes"))
        find_device = AsyncMock(side_effect=AssertionError("probe should not scan without --yes"))

        with (
            patch.object(cli, "_make_client", make_client),
            patch.object(cli, "write_serial_packet", write_serial_packet),
            patch.object(cli, "write_raw", write_raw),
            patch.object(cli, "find_device", find_device),
        ):
            for name, argv in mutating_commands:
                with self.subTest(name=name), redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as raised:
                    cli.run(argv)
                self.assertIsInstance(raised.exception.code, str)
                self.assertIn("--yes", raised.exception.code)

        make_client.assert_not_called()
        write_serial_packet.assert_not_awaited()
        write_raw.assert_not_awaited()
        find_device.assert_not_awaited()

    def test_settings_write_maps_cli_options_to_operation_and_merges_diagnostics(self) -> None:
        client = FakeClient()
        settings_result = object()
        write_device_settings = AsyncMock(return_value=settings_result)
        settings_to_dict = Mock(
            return_value={
                "disable_broadcast": True,
                "disable_buzzer": False,
                "disable_vibration": None,
                "disable_light": True,
                "disable_interest_sensing": False,
                "disable_ambience_light": None,
            }
        )
        make_client = Mock(return_value=client)

        stdout = io.StringIO()
        with (
            patch.object(cli, "_make_client", make_client),
            patch.object(cli, "write_device_settings", write_device_settings),
            patch.object(cli, "settings_to_dict", settings_to_dict),
            redirect_stdout(stdout),
        ):
            exit_code = cli.run(
                [
                    "settings",
                    "write",
                    "--address",
                    "AA:BB",
                    "--timeout",
                    "1.5",
                    "--max-write-size",
                    "23",
                    "--no-response",
                    "--broadcast",
                    "off",
                    "--buzzer",
                    "on",
                    "--vibration",
                    "keep",
                    "--light",
                    "off",
                    "--interest-sensing",
                    "on",
                    "--ambience-light",
                    "keep",
                    "--yes",
                ]
            )

        self.assertEqual(exit_code, 0)
        self.assertTrue(client.entered)
        self.assertTrue(client.exited)
        parsed_args = make_client.call_args.args[0]
        self.assertEqual(parsed_args.address, "AA:BB")
        self.assertEqual(parsed_args.timeout, 1.5)
        self.assertEqual(parsed_args.max_write_size, 23)
        self.assertTrue(parsed_args.no_response)
        write_device_settings.assert_awaited_once_with(
            client,
            disable_broadcast=True,
            disable_buzzer=False,
            disable_vibration=None,
            disable_light=True,
            disable_interest_sensing=False,
            disable_ambience_light=None,
        )
        settings_to_dict.assert_called_once_with(settings_result)
        result = json.loads(stdout.getvalue())
        self.assertEqual(
            result["settings"],
            {
                "disable_broadcast": True,
                "disable_buzzer": False,
                "disable_vibration": None,
                "disable_light": True,
                "disable_interest_sensing": False,
                "disable_ambience_light": None,
            },
        )
        self.assertEqual(result["target"], {"name": "fake-card", "address": "AA:BB"})
        self.assertEqual(result["notifications"], [{"category_hex": "0x1f", "payload_ascii": "ok"}])

    def test_strict_media_size_rejects_mismatched_image_before_ble(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            image_path = Path(tmpdir) / "wide.png"
            write_png(image_path, 120, 80)

            make_client = Mock(side_effect=AssertionError("BLE client should not be constructed for rejected media"))
            upload_file = AsyncMock(side_effect=AssertionError("upload should not start for rejected media"))

            with (
                patch.object(cli, "_make_client", make_client),
                patch.object(cli, "upload_file", upload_file),
                redirect_stdout(io.StringIO()),
                self.assertRaises(SystemExit) as raised,
            ):
                cli.run(["files", "upload", str(image_path), "--yes", "--media-size", "240x320", "--strict-media-size"])

        self.assertIn("PNG is 120x80", str(raised.exception.code))
        self.assertIn("240x320", str(raised.exception.code))
        make_client.assert_not_called()
        upload_file.assert_not_awaited()

    def test_non_strict_media_upload_reports_metadata_and_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            image_path = Path(tmpdir) / "small.png"
            write_png(image_path, 120, 80)
            client = FakeClient()
            make_client = Mock(return_value=client)
            upload_file = AsyncMock(return_value={"remote_name": "badge.png", "bytes_sent": 3})
            stdout = io.StringIO()

            with (
                patch.object(cli, "_make_client", make_client),
                patch.object(cli, "upload_file", upload_file),
                redirect_stdout(stdout),
            ):
                exit_code = cli.run(
                    [
                        "files",
                        "upload",
                        str(image_path),
                        "--remote-name",
                        "badge.png",
                        "--chunk-size",
                        "17",
                        "--yes",
                        "--media-size",
                        "240x320",
                    ]
                )

            result = json.loads(stdout.getvalue())

        self.assertEqual(exit_code, 0)
        self.assertTrue(client.entered)
        self.assertTrue(client.exited)
        upload_file.assert_awaited_once()
        self.assertEqual(result["remote_name"], "badge.png")
        self.assertEqual(result["bytes_sent"], 3)
        self.assertEqual(result["local_name"], image_path.name)
        self.assertNotIn("local_path", result)
        self.assertEqual(result["progress"], [])
        self.assertEqual(result["media"], {"format": "png", "width": 120, "height": 80, "checked": True, "note": None})
        self.assertEqual(result["warnings"], ["PNG is 120x80; MoniCard Web prepares display media as 240x320."])
        self.assertEqual(result["target"], {"name": "fake-card", "address": "AA:BB"})

    def test_no_media_check_upload_skips_metadata_and_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            image_path = Path(tmpdir) / "small.png"
            write_png(image_path, 120, 80)
            client = FakeClient()
            upload_file = AsyncMock(return_value={"remote_name": "badge.png"})
            stdout = io.StringIO()

            with (
                patch.object(cli, "_make_client", Mock(return_value=client)),
                patch.object(cli, "upload_file", upload_file),
                redirect_stdout(stdout),
            ):
                exit_code = cli.run(["files", "upload", str(image_path), "--yes", "--no-media-check"])

            result = json.loads(stdout.getvalue())

        self.assertEqual(exit_code, 0)
        upload_file.assert_awaited_once()
        self.assertNotIn("media", result)
        self.assertNotIn("warnings", result)
        self.assertEqual(result["local_name"], image_path.name)
        self.assertNotIn("local_path", result)


def tearDownModule() -> None:
    if _STUBBED_BLEAK:
        for module_name in (
            "bleak.backends.device",
            "bleak.backends.characteristic",
            "bleak.backends",
            "bleak",
        ):
            sys.modules.pop(module_name, None)


if __name__ == "__main__":
    unittest.main()
