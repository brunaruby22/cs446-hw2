import socket
import threading
from typing import Optional
from rpc.connection import RPCConnection
from rpc.frame import VERSION_1, VERSION_2, RPCError
from rpc.message import RPCRequest, RPCResponse, decode_response, encode_message


class RPCClient:
    def __init__(self, host: Optional[str] = None, port: Optional[int] = None):
        self.host = host
        self.port = port
        self._connection: Optional[RPCConnection] = None
        self._req_id_lock = threading.Lock()
        self._next_request_id = 1

    def next_request_id(self) -> int:
        with self._req_id_lock:
            req_id = self._next_request_id
            self._next_request_id += 1
            return req_id

    def call(
        self,
        *args,
        timeout_ms: int = 2000,
        reuse_connection: bool = False,
        request_id: Optional[int] = None,
        deadline_ms: int = 0,
    ) -> RPCResponse:
        if len(args) == 3 and isinstance(args[2], RPCRequest):
            host, port, request = args
        elif len(args) == 2 and self.host and self.port:
            host, port, request = self.host, self.port, RPCRequest(args[0], args[1])
        elif len(args) == 4:
            host, port, method, params = args
            request = RPCRequest(method, params)
        else:
            raise TypeError(f"Unsupported arguments for call(): {args}")

        req_id = request_id if request_id is not None else (
            request.request_id if request.request_id else self.next_request_id()
        )
        req_deadline = deadline_ms if deadline_ms else request.deadline_ms

        if reuse_connection and self._connection:
            try:
                return self._send_and_recv(
                    self._connection,
                    request,
                    timeout_ms=timeout_ms,
                    request_id=req_id,
                    deadline_ms=req_deadline,
                )
            except RPCError as e:
                if e.close_connection:
                    self._close_current()
                return RPCResponse(
                    ok=False,
                    error={"code": e.code, "message": e.message},
                    version=VERSION_2,
                    request_id=req_id,
                )
            except Exception:
                self._close_current()

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(max(0.001, timeout_ms / 1000.0))
        try:
            sock.connect((host, port))
            conn = RPCConnection(sock)
            if reuse_connection:
                self._connection = conn

            res = self._send_and_recv(
                conn,
                request,
                timeout_ms=timeout_ms,
                request_id=req_id,
                deadline_ms=req_deadline,
            )
            if not reuse_connection:
                conn.close()
            return res
        except socket.timeout as e:
            self._close_current()
            sock.close()
            return RPCResponse(
                ok=False,
                error={"code": "TIMEOUT", "message": str(e) or "Request timed out"},
                version=VERSION_2,
                request_id=req_id,
            )
        except RPCError as e:
            self._close_current()
            sock.close()
            return RPCResponse(
                ok=False,
                error={"code": e.code, "message": e.message},
                version=VERSION_2,
                request_id=req_id,
            )
        except Exception as e:
            self._close_current()
            sock.close()
            return RPCResponse(
                ok=False,
                error={"code": "CONNECTION_ERROR", "message": str(e)},
                version=VERSION_2,
                request_id=req_id,
            )

    def _send_and_recv(
        self,
        conn: RPCConnection,
        request: RPCRequest,
        timeout_ms: int,
        request_id: int,
        deadline_ms: int,
    ) -> RPCResponse:
        conn.sock.settimeout(max(0.001, timeout_ms / 1000.0))
        conn.send_frame(
            encode_message(request),
            version=VERSION_2,
            request_id=request_id,
            deadline_ms=deadline_ms,
        )
        frame = conn.recv_frame_with_meta()
        if frame is None:
            raise ConnectionError("Connection closed by server")
        if frame.version == VERSION_1:
            raise RPCError(
                "UNSUPPORTED_VERSION",
                "Server responded with protocol version 1",
                close_connection=True,
            )
        if frame.version != VERSION_2:
            raise RPCError(
                "PROTOCOL_ERROR",
                f"Unexpected response version {frame.version}",
                close_connection=True,
            )
        if frame.request_id != request_id:
            raise RPCError(
                "PROTOCOL_ERROR",
                f"Response request_id {frame.request_id} != sent {request_id}",
                close_connection=True,
            )
        try:
            resp = decode_response(
                frame.body,
                version=frame.version,
                request_id=frame.request_id,
                deadline_ms=frame.deadline_ms,
            )
        except ValueError as e:
            raise RPCError("PROTOCOL_ERROR", str(e), close_connection=True)
        return resp

    def _close_current(self):
        if self._connection:
            try:
                self._connection.close()
            except Exception:
                pass
            self._connection = None

    def close(self):
        self._close_current()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()