"""MoniCard WFPUSH2 file-transfer protocol helpers.

MoniCard uses the SiFli BLE serial data characteristic with category 0x04 for
file/media upload. Requests carry a watchface header (message id + payload
length). Responses from the firmware carry message id followed directly by the
response body.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

CATEGORY_FILE = 0x04
PHONE_TYPE_IOS = 1
PHONE_TYPE_ANDROID = 2

# MoniCard web uploader uses file type 1 for media upload. SiFli's generic file
# transfer example recommends type 3 for customized zip/file transfer.
FILE_TYPE_MONICARD_MEDIA = 1
FILE_TYPE_CUSTOMIZED = 3
DEFAULT_CHUNK_SIZE = 10_240


class FileCommand(IntEnum):
    START_REQUEST = 0
    START_RESPONSE = 1
    FILE_SEND_START_REQUEST = 2
    FILE_SEND_START_RESPONSE = 3
    FILE_SEND_DATA_REQUEST = 4
    FILE_SEND_DATA_RESPONSE = 5
    FILE_SEND_END_REQUEST = 6
    FILE_SEND_END_RESPONSE = 7
    END_REQUEST = 8
    END_RESPONSE = 9
    LOSE_CHECK_REQUEST = 10
    LOSE_CHECK_RESPONSE = 11
    ABORT = 12
    FILE_INFO_REQUEST = 13
    FILE_INFO_RESPONSE = 14
    PHOTO_PREVIEW_DATA = 15
    PHOTO_PREVIEW_DATA_RESPONSE = 16


class FileStatus(IntEnum):
    OK = 0
    GENERAL_ERROR = 1
    RECEIVE_ERROR = 2
    LEN_ERROR = 3
    INDEX_ERROR = 4
    STATE_ERROR = 5
    DISCONNECT = 6
    DOWNLOAD_NOT_ONGOING = 7
    REMOTE_ABORT = 8
    REMOTE_FILE_SIZE_CHECK_ERROR = 9
    APP_ERROR = 20
    FILE_SIZE_ALIGNED_MISSING = 21
    FILE_PATH_ERROR = 22
    FILE_TYPE_ERROR = 23
    MEM_MALLOC_ERROR = 24
    FILE_OPEN_ERROR = 25
    FILE_INFO_ERROR = 26
    FILE_WRITE_ERROR = 27
    FILE_CLOSE_ERROR = 28
    FILE_EXTENSION_ERROR = 29
    MKDIR_ERROR = 30
    SWITCH_DIRECTORY_ERROR = 31
    BLE_PARAMETERS_NULL = 32
    MEM_NOT_CONTINUOUS = 33
    FILE_SIZE_ERROR = 34
    CRC_INIT_ERROR = 35
    CRC_CALCULATE_ERROR = 36
    SPACE_ERROR = 37
    TIMEOUT_ERROR = 38
    UI_INVALID = 39
    BLE_DISCONNECT = 40
    USER_ABORT = 41
    RECV_DATA_TIMEOUT = 42


@dataclass(frozen=True)
class TransferBytes:
    raw_length: int
    aligned_length: int
    crc: int
    payload: bytes


@dataclass(frozen=True)
class FileResponse:
    command: int
    body: bytes

    @property
    def status(self) -> int | None:
        return read_status(self.body)


def u16le(value: int) -> bytes:
    return int(value).to_bytes(2, "little", signed=False)


def u32le(value: int) -> bytes:
    return int(value).to_bytes(4, "little", signed=False)


def read_u16le(data: bytes | bytearray | memoryview, offset: int = 0) -> int:
    raw = bytes(data)
    return int.from_bytes(raw[offset : offset + 2], "little", signed=False)


def read_u32le(data: bytes | bytearray | memoryview, offset: int = 0) -> int:
    raw = bytes(data)
    return int.from_bytes(raw[offset : offset + 4], "little", signed=False)


def encode_file_message(command: int, payload: bytes | bytearray | memoryview = b"") -> bytes:
    payload_bytes = bytes(payload)
    return u16le(command) + u16le(len(payload_bytes)) + payload_bytes


def parse_file_response(payload: bytes | bytearray | memoryview) -> FileResponse:
    raw = bytes(payload)
    if len(raw) < 2:
        raise ValueError("file response payload is shorter than command")
    return FileResponse(command=read_u16le(raw, 0), body=raw[2:])


def read_status(body: bytes | bytearray | memoryview) -> int | None:
    raw = bytes(body)
    if len(raw) < 2:
        return None
    return read_u16le(raw, 0)


def assert_status_ok(body: bytes | bytearray | memoryview, label: str) -> None:
    status = read_status(body)
    if status not in (None, FileStatus.OK):
        name = FileStatus(status).name if status in FileStatus._value2member_map_ else "UNKNOWN"
        raise RuntimeError(f"{label} failed: status={status} ({name}) body={bytes(body).hex(' ')}")


def encode_start(total_length: int, *, file_type: int = FILE_TYPE_MONICARD_MEDIA, phone_type: int = PHONE_TYPE_ANDROID) -> bytes:
    payload = u16le(file_type) + bytes((phone_type,)) + u32le(total_length)
    return encode_file_message(FileCommand.START_REQUEST, payload)


def encode_file_info(packet_count: int) -> bytes:
    return encode_file_message(FileCommand.FILE_INFO_REQUEST, u32le(packet_count))


def encode_file_send_start(total_length: int, filename: str) -> bytes:
    name_bytes = filename.encode("utf-8")
    payload = u32le(total_length) + u16le(len(name_bytes)) + name_bytes
    return encode_file_message(FileCommand.FILE_SEND_START_REQUEST, payload)


def encode_file_data(index: int, chunk: bytes | bytearray | memoryview) -> bytes:
    return encode_file_message(FileCommand.FILE_SEND_DATA_REQUEST, u32le(index) + bytes(chunk))


def encode_file_send_end() -> bytes:
    # MoniCard web sends a two-byte zero body; SiFli firmware ignores the body.
    return encode_file_message(FileCommand.FILE_SEND_END_REQUEST, b"\x00\x00")


def encode_transfer_end() -> bytes:
    return encode_file_message(FileCommand.END_REQUEST)


def encode_lose_check_response() -> bytes:
    return encode_file_message(FileCommand.LOSE_CHECK_RESPONSE, b"\x00\x00")


def encode_abort(reason: int = int(FileStatus.USER_ABORT)) -> bytes:
    return encode_file_message(FileCommand.ABORT, bytes((reason & 0xFF,)))


def crc32_mpeg2(data: bytes | bytearray | memoryview) -> int:
    crc = 0xFFFFFFFF
    poly = 0x04C11DB7
    for byte in bytes(data):
        crc ^= (byte << 24) & 0xFFFFFFFF
        for _ in range(8):
            if crc & 0x80000000:
                crc = ((crc << 1) ^ poly) & 0xFFFFFFFF
            else:
                crc = (crc << 1) & 0xFFFFFFFF
    return crc & 0xFFFFFFFF


def prepare_transfer_bytes(raw: bytes | bytearray | memoryview) -> TransferBytes:
    raw_bytes = bytes(raw)
    aligned_length = (len(raw_bytes) + 3) & ~3
    padded = raw_bytes + (b"\x00" * (aligned_length - len(raw_bytes)))
    crc = crc32_mpeg2(padded)
    return TransferBytes(
        raw_length=len(raw_bytes),
        aligned_length=aligned_length,
        crc=crc,
        payload=padded + u32le(crc),
    )


def chunk_payload(payload: bytes | bytearray | memoryview, *, chunk_size: int = DEFAULT_CHUNK_SIZE) -> list[bytes]:
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    raw = bytes(payload)
    return [raw[index : index + chunk_size] for index in range(0, len(raw), chunk_size)]
