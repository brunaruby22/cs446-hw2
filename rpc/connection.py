import socket
from rpc.frame import pack_frame, unpack_header

class RPCConnection:
    def __init__(self, sock: socket.socket):
        self.sock = sock

    def send_frame(self, body_bytes: bytes):
        frame = pack_frame(body_bytes)
        self.sock.sendall(frame)

    def recv_frame(self) -> bytes:
        header = self._recv_all(5)
        if not header:
            return None
        length = unpack_header(header)
        body = self._recv_all(length)
        if body is None:
            return None
        return body

    def _recv_all(self, n: int) -> bytes:
        data = bytearray()
        while len(data) < n:
            packet = self.sock.recv(n - len(data))
            if not packet:
                return None
            data.extend(packet)
        return bytes(data)

    def close(self):
        self.sock.close()
