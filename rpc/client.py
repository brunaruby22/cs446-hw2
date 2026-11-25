from rpc.message import RPCRequest, RPCResponse, encode_message, decode_response
from rpc.connection import RPCConnection
import socket
from typing import Optional

class RPCClient:
    def __init__(self, host: Optional[str] = None, port: Optional[int] = None):
        self.host = host
        self.port = port
        self._connection = None

    def call(self, *args, timeout_ms: int = 2000, reuse_connection: bool = False) -> RPCResponse:
        # Case 1: call(host, port, request) where request is RPCRequest
        if len(args) == 3 and isinstance(args[2], RPCRequest):
            host, port, request = args
        # Case 2: call(method, params) where host/port were provided in __init__
        elif len(args) == 2 and self.host and self.port:
            host, port, request = self.host, self.port, RPCRequest(args[0], args[1])
        # Case 3: call(host, port, method, params)
        elif len(args) == 4:
            host, port, method, params = args
            request = RPCRequest(method, params)
        else:
            raise TypeError(f"Unsupported arguments for call(): {args}")

        if reuse_connection and self._connection:
            try:
                return self._send_and_recv(self._connection, request, timeout_ms)
            except Exception:
                self._connection = None

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout_ms / 1000.0)
        try:
            sock.connect((host, port))
            conn = RPCConnection(sock)
            if reuse_connection:
                self._connection = conn
            
            res = self._send_and_recv(conn, request, timeout_ms)
            if not reuse_connection:
                conn.close()
            return res
        except Exception as e:
            sock.close()
            return RPCResponse(ok=False, error={"code": "CONNECTION_ERROR", "message": str(e)})

    def _send_and_recv(self, conn: RPCConnection, request: RPCRequest, timeout_ms: int) -> RPCResponse:
        conn.send_frame(encode_message(request))
        body = conn.recv_frame()
        if body is None:
            raise ConnectionError("Connection closed by server")
        return decode_response(body)

    def close(self):
        if self._connection:
            self._connection.close()
            self._connection = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

