"""Async BLE helpers for MoniCard-0103."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

from bleak import BleakClient, BleakScanner
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice

from .constants import (
    APP_CHARACTERISTIC_UUID,
    KNOWN_CHARACTERISTICS,
    MONICARD_MANUFACTURER_ID,
    NOTIFIABLE_CHARACTERISTICS,
    SERIAL_DATA_CHARACTERISTIC_UUID,
    TARGET_NAME,
)
from .serial_protocol import PacketError, decode_packet, encode_packet
from .uuid_tools import ascii_prefix_from_reversed_uuid


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def bytes_hex(data: bytes | bytearray | memoryview) -> str:
    return bytes(data).hex(" ")


def ascii_preview(data: bytes | bytearray | memoryview) -> str:
    return "".join(chr(byte) if 32 <= byte < 127 else "." for byte in bytes(data))


def parse_int(text: str) -> int:
    return int(text, 0)


def adv_to_dict(device: BLEDevice, adv: Any) -> dict[str, Any]:
    manufacturer_data = {str(key): bytes(value).hex() for key, value in adv.manufacturer_data.items()}
    monicard_payload = manufacturer_data.get(str(MONICARD_MANUFACTURER_ID))
    return {
        "address": device.address,
        "name": device.name or adv.local_name,
        "device_name": device.name,
        "local_name": adv.local_name,
        "rssi": adv.rssi,
        "tx_power": adv.tx_power,
        "manufacturer_data": manufacturer_data,
        "monicard_manufacturer_payload": monicard_payload,
        "service_data": {str(key): bytes(value).hex() for key, value in adv.service_data.items()},
        "service_uuids": list(adv.service_uuids),
    }


async def scan(timeout: float = 10.0) -> list[dict[str, Any]]:
    devices = await BleakScanner.discover(timeout=timeout, return_adv=True)
    return [adv_to_dict(device, adv) for device, adv in devices.values()]


async def find_device(*, name: str = TARGET_NAME, address: str | None = None, timeout: float = 10.0) -> BLEDevice:
    wanted_address = address.upper() if address else None

    def matches(device: BLEDevice, adv: Any) -> bool:
        seen_name = device.name or adv.local_name
        if wanted_address and device.address.upper() == wanted_address:
            return True
        return seen_name == name

    device = await BleakScanner.find_device_by_filter(matches, timeout=timeout)
    if device is not None:
        return device
    label = address or name
    raise RuntimeError(f"BLE device not found: {label}")


def characteristic_to_dict(char: BleakGATTCharacteristic) -> dict[str, Any]:
    return {
        "handle": char.handle,
        "uuid": char.uuid,
        "sifli_ascii_prefix": ascii_prefix_from_reversed_uuid(char.uuid),
        "description": char.description,
        "properties": list(char.properties),
        "max_write_without_response_size": char.max_write_without_response_size,
        "descriptors": [
            {"handle": desc.handle, "uuid": desc.uuid, "description": desc.description}
            for desc in char.descriptors
        ],
    }


async def dump_gatt(
    *,
    name: str = TARGET_NAME,
    address: str | None = None,
    timeout: float = 10.0,
    read_values: bool = True,
    read_descriptors: bool = False,
) -> dict[str, Any]:
    """Connect and dump GATT metadata.

    Descriptor reads are disabled by default. On this Mac/Bleak/CoreBluetooth
    setup, reading the CCCD descriptor raised an AssertionError in Bleak 3.0.2.
    """

    device = await find_device(name=name, address=address, timeout=timeout)
    result: dict[str, Any] = {
        "captured_at": now_iso(),
        "target": {"address": device.address, "name": device.name},
        "services": [],
    }
    async with BleakClient(device, timeout=30) as client:
        result["connected"] = client.is_connected
        result["client_name"] = client.name
        result["client_address"] = client.address
        result["mtu_size"] = client.mtu_size
        for service in client.services:
            service_entry: dict[str, Any] = {
                "handle": service.handle,
                "uuid": service.uuid,
                "sifli_ascii_prefix": ascii_prefix_from_reversed_uuid(service.uuid),
                "description": service.description,
                "characteristics": [],
            }
            for char in service.characteristics:
                char_entry = characteristic_to_dict(char)
                if read_values and "read" in char.properties:
                    try:
                        data = await asyncio.wait_for(client.read_gatt_char(char), timeout=5)
                        char_entry["read"] = {
                            "len": len(data),
                            "hex": bytes_hex(data),
                            "ascii": ascii_preview(data),
                        }
                    except Exception as exc:  # BLE stacks raise backend-specific exceptions.
                        char_entry["read_error"] = f"{type(exc).__name__}: {exc}"
                if read_descriptors:
                    for descriptor in char_entry["descriptors"]:
                        try:
                            data = await asyncio.wait_for(client.read_gatt_descriptor(descriptor["handle"]), timeout=5)
                            descriptor["read"] = {"len": len(data), "hex": bytes_hex(data), "ascii": ascii_preview(data)}
                        except Exception as exc:
                            descriptor["read_error"] = f"{type(exc).__name__}: {exc}"
                service_entry["characteristics"].append(char_entry)
            result["services"].append(service_entry)
    return result


async def read_known(
    *,
    name: str = TARGET_NAME,
    address: str | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    device = await find_device(name=name, address=address, timeout=timeout)
    values: dict[str, Any] = {"captured_at": now_iso(), "target": {"address": device.address, "name": device.name}, "values": {}}
    async with BleakClient(device, timeout=30) as client:
        for label, uuid in KNOWN_CHARACTERISTICS.items():
            try:
                data = await asyncio.wait_for(client.read_gatt_char(uuid), timeout=5)
                values["values"][label] = {"uuid": uuid, "len": len(data), "hex": bytes_hex(data), "ascii": ascii_preview(data)}
            except Exception as exc:
                values["values"][label] = {"uuid": uuid, "error": f"{type(exc).__name__}: {exc}"}
    return values


NotifyCallback = Callable[[dict[str, Any]], Awaitable[None] | None]


async def monitor_notifications(
    *,
    seconds: float = 10.0,
    name: str = TARGET_NAME,
    address: str | None = None,
    timeout: float = 10.0,
    uuids: list[str] | None = None,
    callback: NotifyCallback | None = None,
) -> list[dict[str, Any]]:
    device = await find_device(name=name, address=address, timeout=timeout)
    events: list[dict[str, Any]] = []
    notify_uuids = uuids or list(NOTIFIABLE_CHARACTERISTICS.values())
    async with BleakClient(device, timeout=30) as client:
        def on_notify(sender: BleakGATTCharacteristic, data: bytearray) -> None:
            event: dict[str, Any] = {
                "time": now_iso(),
                "handle": sender.handle,
                "uuid": sender.uuid,
                "len": len(data),
                "hex": bytes_hex(data),
                "ascii": ascii_preview(data),
            }
            if sender.uuid == SERIAL_DATA_CHARACTERISTIC_UUID:
                try:
                    event["serial_packet"] = decode_packet(data).to_dict()
                except PacketError as exc:
                    event["serial_packet_error"] = str(exc)
            events.append(event)
            if callback:
                maybe = callback(event)
                if asyncio.iscoroutine(maybe):
                    asyncio.create_task(maybe)

        started: list[str] = []
        for uuid in notify_uuids:
            await client.start_notify(uuid, on_notify)
            started.append(uuid)
        try:
            await asyncio.sleep(seconds)
        finally:
            for uuid in started:
                await client.stop_notify(uuid)
    return events


async def write_raw(
    *,
    characteristic_uuid: str,
    data: bytes,
    response: bool = True,
    wait_seconds: float = 1.0,
    name: str = TARGET_NAME,
    address: str | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    device = await find_device(name=name, address=address, timeout=timeout)
    events: list[dict[str, Any]] = []
    async with BleakClient(device, timeout=30) as client:
        async def capture(event: dict[str, Any]) -> None:
            events.append(event)

        started: list[str] = []
        for uuid in NOTIFIABLE_CHARACTERISTICS.values():
            try:
                def on_notify(sender: BleakGATTCharacteristic, payload: bytearray) -> None:
                    event = {
                        "time": now_iso(),
                        "handle": sender.handle,
                        "uuid": sender.uuid,
                        "len": len(payload),
                        "hex": bytes_hex(payload),
                        "ascii": ascii_preview(payload),
                    }
                    if sender.uuid == SERIAL_DATA_CHARACTERISTIC_UUID:
                        try:
                            event["serial_packet"] = decode_packet(payload).to_dict()
                        except PacketError as exc:
                            event["serial_packet_error"] = str(exc)
                    events.append(event)

                await client.start_notify(uuid, on_notify)
                started.append(uuid)
            except Exception:
                pass
        await client.write_gatt_char(characteristic_uuid, data, response=response)
        await asyncio.sleep(wait_seconds)
        for uuid in started:
            await client.stop_notify(uuid)
    return {
        "target": {"address": device.address, "name": device.name},
        "wrote": {"uuid": characteristic_uuid, "len": len(data), "hex": bytes_hex(data), "response": response},
        "notifications": events,
    }


async def write_serial_packet(
    *,
    category_id: int,
    payload: bytes,
    response: bool = True,
    wait_seconds: float = 2.0,
    name: str = TARGET_NAME,
    address: str | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    packet = encode_packet(category_id, payload)
    result = await write_raw(
        characteristic_uuid=SERIAL_DATA_CHARACTERISTIC_UUID,
        data=packet,
        response=response,
        wait_seconds=wait_seconds,
        name=name,
        address=address,
        timeout=timeout,
    )
    result["serial_packet"] = decode_packet(packet).to_dict()
    return result


def dump_json(data: Any, output: Path | None = None) -> None:
    text = json.dumps(data, indent=2, ensure_ascii=False)
    print(text)
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text + "\n")
