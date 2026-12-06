import socket
from dataclasses import dataclass
from typing import Optional
from rpc.frame import (
    VERSION_1,
    VERSION_2,
    HEADER_SIZE_V1,
    HEADER_SIZE_V2,
    FrameHeader,
    pack_frame,
    parse_version_byte,
    unpack_rest_of_header,
)


@dataclass
class ReceivedFrame:
    version: int
    body: bytes
    request_id: int = 0
    deadline_ms: int = 0


class RPCConnection:
    def __init__(self, sock: socket.socket):
        self.sock = sock

    def send_frame(
        self,
        body_bytes: bytes,
        version: int = VERSION_2,
        request_id: int = 0,
        deadline_ms: int = 0,
    ):
        frame = pack_frame(
            body_bytes,
            version=version,
            request_id=request_id,
            deadline_ms=deadline_ms,
        )
        self.sock.sendall(frame)

    def recv_frame_with_meta(self) -> Optional[ReceivedFrame]:
        ver_byte = self._recv_all(1)
        if not ver_byte:
            return None
        version = parse_version_byte(ver_byte)
        rest_len = (HEADER_SIZE_V1 - 1) if version == VERSION_1 else (HEADER_SIZE_V2 - 1)
        rest_bytes = self._recv_all(rest_len)
        if rest_bytes is None:
            return None
        header: FrameHeader = unpack_rest_of_header(version, rest_bytes)
        body = self._recv_all(header.length)
        if body is None:
            return None
        return ReceivedFrame(
            version=header.version,
            body=body,
            request_id=header.request_id,
            deadline_ms=header.deadline_ms,
        )

    def recv_frame(self) -> Optional[bytes]:
        frame = self.recv_frame_with_meta()
        if frame is None:
            return None
        return frame.body

    def _recv_all(self, n: int) -> Optional[bytes]:
        if n == 0:
            return b""
        data = bytearray()
        while len(data) < n:
            packet = self.sock.recv(n - len(data))
            if not packet:
                return None
            data.extend(packet)
        return bytes(data)

    def close(self):
        self.sock.close()