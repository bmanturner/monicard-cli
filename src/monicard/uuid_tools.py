"""Helpers for decoding SiFli byte-array UUIDs as exposed by CoreBluetooth."""

from __future__ import annotations

from uuid import UUID


def reversed_uuid_bytes(uuid_text: str) -> bytes:
    """Return the UUID bytes in reverse order.

    SiFli examples define 128-bit UUIDs as byte arrays beginning with ASCII
    strings such as b"sifli_app". CoreBluetooth reports the observed UUID text
    with those bytes reversed, so reversing the UUID bytes recovers the prefix.
    """

    return UUID(uuid_text).bytes[::-1]


def ascii_prefix_from_reversed_uuid(uuid_text: str) -> str:
    """Decode the leading printable ASCII bytes from reversed UUID bytes."""

    chars: list[str] = []
    for byte in reversed_uuid_bytes(uuid_text):
        if byte < 32 or byte >= 127:
            break
        chars.append(chr(byte))
    return "".join(chars)
