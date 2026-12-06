import struct
from dataclasses import dataclass

VERSION_1 = 1
VERSION_2 = 2
VERSION = VERSION_1  # Kept for backwards compatibility with existing imports

HEADER_SIZE_V1 = 5
HEADER_SIZE_V2 = 17
MAX_FRAME_SIZE = 1048576


@dataclass(frozen=True)
class FrameHeader:
    version: int
    length: int
    request_id: int = 0
    deadline_ms: int = 0


class RPCError(Exception):
    def __init__(self, code, message, close_connection=False):
        self.code = code
        self.message = message
        self.close_connection = close_connection
        super().__init__(self.message)


class UnsupportedVersionError(RPCError):
    def __init__(self):
        super().__init__("UNSUPPORTED_VERSION", "Unsupported protocol version", close_connection=True)


class FrameTooLargeError(RPCError):
    def __init__(self):
        super().__init__("FRAME_TOO_LARGE", "Frame too large", close_connection=True)


class DeadlineExceededError(RPCError):
    def __init__(self, message="Deadline exceeded", close_connection=False):
        super().__init__("DEADLINE_EXCEEDED", message, close_connection=close_connection)


def pack_frame(
    body_bytes: bytes,
    version: int = VERSION_2,
    request_id: int = 0,
    deadline_ms: int = 0,
) -> bytes:
    length = len(body_bytes)
    if length > MAX_FRAME_SIZE:
        raise FrameTooLargeError()
    if version == VERSION_1:
        return struct.pack(">BI", VERSION_1, length) + body_bytes
    if version == VERSION_2:
        return struct.pack(">BIQI", VERSION_2, length, request_id, deadline_ms) + body_bytes
    raise UnsupportedVersionError()


def parse_version_byte(version_byte: bytes) -> int:
    if not version_byte or len(version_byte) < 1:
        raise ValueError("Missing version byte")
    version = version_byte[0]
    if version not in (VERSION_1, VERSION_2):
        raise UnsupportedVersionError()
    return version


def unpack_rest_of_header(version: int, rest_bytes: bytes) -> FrameHeader:
    if version == VERSION_1:
        if len(rest_bytes) < HEADER_SIZE_V1 - 1:
            raise ValueError("V1 header too short")
        (length,) = struct.unpack(">I", rest_bytes[:4])
        if length > MAX_FRAME_SIZE:
            raise FrameTooLargeError()
        return FrameHeader(version=VERSION_1, length=length, request_id=0, deadline_ms=0)

    if version == VERSION_2:
        if len(rest_bytes) < HEADER_SIZE_V2 - 1:
            raise ValueError("V2 header too short")
        length, request_id, deadline_ms = struct.unpack(">IQI", rest_bytes[:16])
        if length > MAX_FRAME_SIZE:
            raise FrameTooLargeError()
        return FrameHeader(
            version=VERSION_2,
            length=length,
            request_id=request_id,
            deadline_ms=deadline_ms,
        )

    raise UnsupportedVersionError()


def unpack_header(header_bytes: bytes) -> FrameHeader:
    if not header_bytes:
        raise ValueError("Header too short")
    version = parse_version_byte(header_bytes[:1])
    return unpack_rest_of_header(version, header_bytes[1:])