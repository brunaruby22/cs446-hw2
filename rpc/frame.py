import struct

VERSION = 1
MAX_FRAME_SIZE = 1048576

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

def pack_frame(body_bytes: bytes) -> bytes:
    length = len(body_bytes)
    if length > MAX_FRAME_SIZE:
        raise FrameTooLargeError()
    return struct.pack(">BI", VERSION, length) + body_bytes

def unpack_header(header_bytes: bytes):
    if len(header_bytes) < 5:
        raise ValueError("Header too short")
    version, length = struct.unpack(">BI", header_bytes)
    if version != VERSION:
        raise UnsupportedVersionError()
    if length > MAX_FRAME_SIZE:
        raise FrameTooLargeError()
    return length
