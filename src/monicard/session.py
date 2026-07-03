"""Stateful MoniCard BLE serial client."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from bleak import BleakClient
from bleak.backends.characteristic import BleakGATTCharacteristic

from .ble import bytes_hex, find_device, now_iso
from .constants import SERIAL_DATA_CHARACTERISTIC_UUID, TARGET_NAME
from .control_protocol import CATEGORY_CONTROL, parse_control_response
from .serial_protocol import (
    FLAG_COMPLETE,
    FLAG_CONTINUE,
    FLAG_FIRST,
    FLAG_LAST,
    PacketError,
    decode_packet,
    fragment_payload,
)
from .watchface_protocol import CATEGORY_FILE, FileCommand, encode_lose_check_response, parse_file_response


@dataclass
class _Waiter:
    category_id: int
    command: int
    future: asyncio.Future[bytes]


@dataclass(frozen=True)
class SerialNotification:
    time: str
    category_id: int
    payload: bytes
    command: int | None
    raw: bytes

    def to_dict(self) -> dict[str, Any]:
        return {
            "time": self.time,
            "category_id": self.category_id,
            "category_hex": f"0x{self.category_id:02x}",
            "command": self.command,
            "payload_len": len(self.payload),
            "payload_hex": self.payload.hex(" "),
            "raw_hex": self.raw.hex(" "),
        }


class MoniCardClient:
    def __init__(
        self,
        *,
        name: str = TARGET_NAME,
        address: str | None = None,
        scan_timeout: float = 10.0,
        connect_timeout: float = 30.0,
        max_write_size: int = 512,
        response: bool = True,
        write_delay: float = 0.03,
    ) -> None:
        self.name = name
        self.address = address
        self.scan_timeout = scan_timeout
        self.connect_timeout = connect_timeout
        self.max_write_size = max_write_size
        self.response = response
        self.write_delay = write_delay
        self.client: BleakClient | None = None
        self.target: dict[str, str | None] | None = None
        self.notifications: list[SerialNotification] = []
        self._waiters: list[_Waiter] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self._assembling_category: int | None = None
        self._assembling_expected_len: int | None = None
        self._assembling_buffer = bytearray()

    async def __aenter__(self) -> "MoniCardClient":
        await self.connect()
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        await self.disconnect()

    async def connect(self) -> None:
        self._loop = asyncio.get_running_loop()
        device = await find_device(name=self.name, address=self.address, timeout=self.scan_timeout)
        self.client = BleakClient(device, timeout=self.connect_timeout)
        await self.client.connect()
        self.target = {"address": device.address, "name": device.name}
        await self.client.start_notify(SERIAL_DATA_CHARACTERISTIC_UUID, self._on_notify)

    async def disconnect(self) -> None:
        client = self.client
        if client is None:
            return
        try:
            if client.is_connected:
                try:
                    await client.stop_notify(SERIAL_DATA_CHARACTERISTIC_UUID)
                except Exception:
                    pass
                await client.disconnect()
        finally:
            self.client = None
            self._reset_reassembly()
            for waiter in self._waiters:
                if not waiter.future.done():
                    waiter.future.cancel()
            self._waiters.clear()

    def _on_notify(self, sender: BleakGATTCharacteristic, data: bytearray) -> None:
        if self._loop is None:
            return
        handle = getattr(sender, "handle", None)
        uuid = getattr(sender, "uuid", None)
        self._loop.call_soon_threadsafe(self._handle_notify, bytes(data), handle, uuid)

    def _handle_notify(self, data: bytes, handle: int | None, uuid: str | None) -> None:
        try:
            packet = decode_packet(data, strict=False)
        except PacketError:
            return

        payload = self._reassemble(packet_category=packet.category_id, flag=packet.flag, payload=packet.payload, declared_length=packet.declared_length)
        if payload is None:
            return

        command = int.from_bytes(payload[:2], "little") if len(payload) >= 2 else None
        notification = SerialNotification(
            time=now_iso(),
            category_id=packet.category_id,
            payload=payload,
            command=command,
            raw=data,
        )
        self.notifications.append(notification)

        if packet.category_id == CATEGORY_FILE and command == FileCommand.LOSE_CHECK_REQUEST:
            asyncio.create_task(self.send_category(CATEGORY_FILE, encode_lose_check_response()))

        if command is None:
            return
        for waiter in list(self._waiters):
            if waiter.category_id == packet.category_id and waiter.command == command and not waiter.future.done():
                waiter.future.set_result(payload)
                self._waiters.remove(waiter)
                break

    def _reassemble(self, *, packet_category: int, flag: int, payload: bytes, declared_length: int | None) -> bytes | None:
        if flag == FLAG_COMPLETE:
            return payload
        if flag == FLAG_FIRST:
            self._assembling_category = packet_category
            self._assembling_expected_len = declared_length
            self._assembling_buffer = bytearray(payload)
            if declared_length is not None and len(self._assembling_buffer) >= declared_length:
                complete = bytes(self._assembling_buffer[:declared_length])
                self._reset_reassembly()
                return complete
            return None
        if flag in (FLAG_CONTINUE, FLAG_LAST):
            if self._assembling_category != packet_category or self._assembling_expected_len is None:
                self._reset_reassembly()
                return None
            self._assembling_buffer.extend(payload)
            if flag == FLAG_LAST or len(self._assembling_buffer) >= self._assembling_expected_len:
                complete = bytes(self._assembling_buffer[: self._assembling_expected_len])
                self._reset_reassembly()
                return complete
        return None

    def _reset_reassembly(self) -> None:
        self._assembling_category = None
        self._assembling_expected_len = None
        self._assembling_buffer = bytearray()

    async def send_category(self, category_id: int, payload: bytes | bytearray | memoryview) -> list[bytes]:
        if self.client is None or not self.client.is_connected:
            raise RuntimeError("not connected")
        packets = fragment_payload(category_id, bytes(payload), max_write_size=self.max_write_size)
        for packet in packets:
            await self.client.write_gatt_char(SERIAL_DATA_CHARACTERISTIC_UUID, packet, response=self.response)
            if self.write_delay:
                await asyncio.sleep(self.write_delay)
        return packets

    async def send_and_wait(
        self,
        category_id: int,
        payload: bytes | bytearray | memoryview,
        *,
        expected_command: int,
        timeout: float = 10.0,
    ) -> bytes:
        if self._loop is None:
            self._loop = asyncio.get_running_loop()
        future: asyncio.Future[bytes] = self._loop.create_future()
        waiter = _Waiter(category_id=category_id, command=int(expected_command), future=future)
        self._waiters.append(waiter)
        try:
            await self.send_category(category_id, payload)
            return await asyncio.wait_for(future, timeout=timeout)
        except Exception:
            if waiter in self._waiters:
                self._waiters.remove(waiter)
            raise

    async def send_file_command(
        self,
        payload: bytes | bytearray | memoryview,
        *,
        expected_command: int,
        timeout: float = 10.0,
    ) -> bytes:
        response_payload = await self.send_and_wait(
            CATEGORY_FILE,
            payload,
            expected_command=expected_command,
            timeout=timeout,
        )
        return parse_file_response(response_payload).body

    async def send_control_command(
        self,
        payload: bytes | bytearray | memoryview,
        *,
        expected_command: int,
        timeout: float = 10.0,
    ) -> bytes:
        response_payload = await self.send_and_wait(
            CATEGORY_CONTROL,
            payload,
            expected_command=expected_command,
            timeout=timeout,
        )
        return parse_control_response(response_payload).body

    def diagnostics(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "notifications": [notification.to_dict() for notification in self.notifications],
        }


def notification_summary(notifications: list[SerialNotification]) -> list[dict[str, Any]]:
    return [notification.to_dict() for notification in notifications]
