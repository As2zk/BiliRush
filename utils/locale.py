import base64
from datetime import datetime, timezone


def _encode_varint(value: int) -> bytes:
    chunks = bytearray()
    while value > 0x7F:
        chunks.append((value & 0x7F) | 0x80)
        value >>= 7
    chunks.append(value)
    return bytes(chunks)


def _encode_length_delimited(field_number: int, value: bytes) -> bytes:
    tag = (field_number << 3) | 2
    return _encode_varint(tag) + _encode_varint(len(value)) + value


def _encode_string(field_number: int, value: str) -> bytes:
    return _encode_length_delimited(field_number, value.encode("utf-8"))


def _encode_locale(language: str, region: str, script: str = "") -> bytes:
    payload = bytearray()
    if language:
        payload.extend(_encode_string(1, language))
    if script:
        payload.extend(_encode_string(2, script))
    if region:
        payload.extend(_encode_string(3, region))
    return bytes(payload)


def _format_utc_offset(dt: datetime | None = None) -> str:
    current = dt or datetime.now().astimezone()
    offset = current.utcoffset() or timezone.utc.utcoffset(current)
    if offset is None:
        return "+00:00"
    total_minutes = int(offset.total_seconds() // 60)
    sign = "+" if total_minutes >= 0 else "-"
    total_minutes = abs(total_minutes)
    hours, minutes = divmod(total_minutes, 60)
    return f"{sign}{hours:02d}:{minutes:02d}"


def build_bili_locale_bin(
    language: str = "zh",
    script: str = "Hans",
    region: str = "CN",
    timezone_name: str = "Asia/Shanghai",
    utc_offset: str | None = None,
) -> str:
    payload = bytearray()
    payload.extend(_encode_length_delimited(1, _encode_locale(language, region, script)))
    payload.extend(_encode_length_delimited(2, _encode_locale(language, region)))
    payload.extend(_encode_string(4, timezone_name))
    payload.extend(_encode_string(5, utc_offset or _format_utc_offset()))
    return base64.b64encode(payload).decode("ascii")
