import socket
from rpc.connection import RPCConnection
from rpc.message import RPCRequest, RPCResponse, encode_message, decode_response

class RPCClient:
    def __init__(self):
        self._connection = None

    def call(self, host: str, port: int, request: RPCRequest, timeout_ms: int = 2000, reuse_connection: bool = False) -> RPCResponse:
        if reuse_connection and self._connection:
            try:
                self._send_and_recv(request, timeout_ms)
                return self._last_response
            except Exception:
                self._connection = None # Reset connection on error

        # New connection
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
            # Map to a generic response for consistency, though the spec mentions client-side error codes
            return RPCResponse(ok=False, error={"code": "CONNECTION_ERROR", "message": str(e)})

    def _send_and_recv(self, conn_or_self, request: RPCRequest, timeout_ms: int):
        conn = conn_or_self if isinstance(conn_or_self, RPCConnection) else self._connection
        conn.send_frame(encode_message(request))
        body = conn.recv_frame()
        if body is None:
            raise ConnectionError("Connection closed by server")
        self._last_response = decode_response(body)
        return self._last_response

    def close(self):
        if self._connection:
            self._connection.close()
            self._connection = None
