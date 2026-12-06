import inspect
import logging
import socket
import threading
import time
from typing import Callable
from rpc.connection import RPCConnection
from rpc.frame import (
    VERSION_1,
    VERSION_2,
    DeadlineExceededError,
    FrameTooLargeError,
    RPCError,
    UnsupportedVersionError,
    parse_version_byte,
    unpack_rest_of_header,
)
from rpc.message import RPCRequest, RPCResponse, decode_request, encode_message


class RPCServer:
    def __init__(self, host: str, port: int):
        self.host = host
        self.port = port
        self.running = False
        self._server_sock = None
        self._threads = []
        self._threads_lock = threading.Lock()
        self.ready_callback = None

    def start(self, handler_func: Callable):
        self.running = True
        self._server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server_sock.bind((self.host, self.port))
        self._server_sock.listen(128)
        self._server_sock.settimeout(0.5)

        if self.ready_callback:
            self.ready_callback()

        def accept_loop():
            while self.running:
                try:
                    conn, _addr = self._server_sock.accept()
                    t = threading.Thread(
                        target=self._handle_client,
                        args=(conn, handler_func),
                        daemon=True,
                    )
                    t.start()
                    with self._threads_lock:
                        self._threads.append(t)
                except socket.timeout:
                    continue
                except OSError:
                    break
                except Exception:
                    if self.running:
                        logging.exception("Accept error")
                    break

        threading.Thread(target=accept_loop, daemon=True).start()

    def _invoke_handler(self, handler_func: Callable, request: RPCRequest) -> RPCResponse:
        sig = inspect.signature(handler_func)
        params = list(sig.parameters.values())
        accepts_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)
        positional_params = [
            p
            for p in params
            if p.kind
            in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        if accepts_varargs or len(positional_params) >= 2:
            return handler_func(request, {"version": request.version, "request_id": request.request_id, "deadline_ms": request.deadline_ms})
        return handler_func(request)

    def _send_error_response(
        self,
        conn: RPCConnection,
        code: str,
        message: str,
        version: int,
        request_id: int = 0,
    ):
        resp = RPCResponse(
            ok=False,
            error={"code": code, "message": message},
            version=version,
            request_id=request_id,
            deadline_ms=0,
        )
        conn.send_frame(
            encode_message(resp),
            version=version,
            request_id=request_id,
            deadline_ms=0,
        )

    def _handle_client(self, sock: socket.socket, handler_func: Callable):
        conn = RPCConnection(sock)
        try:
            while self.running:
                sock.settimeout(30.0)
                ver_byte = conn._recv_all(1)
                if not ver_byte:
                    break

                try:
                    version = parse_version_byte(ver_byte)
                except UnsupportedVersionError as e:
                    # Per Section 4: UNSUPPORTED_VERSION is sent as a v1 frame, then connection closes
                    self._send_error_response(
                        conn, e.code, e.message, version=VERSION_1, request_id=0
                    )
                    break

                rest_len = 4 if version == VERSION_1 else 16
                rest_bytes = conn._recv_all(rest_len)
                if rest_bytes is None:
                    break

                try:
                    header = unpack_rest_of_header(version, rest_bytes)
                except FrameTooLargeError as e:
                    # Try to read request_id if v2 header was read, else 0
                    req_id = 0
                    if version == VERSION_2 and len(rest_bytes) >= 12:
                        import struct
                        _, req_id, _ = struct.unpack(">IQI", rest_bytes[:16])
                    self._send_error_response(
                        conn, e.code, e.message, version=version, request_id=req_id
                    )
                    break

                body = conn._recv_all(header.length)
                if body is None:
                    break

                try:
                    request = decode_request(
                        body,
                        version=header.version,
                        request_id=header.request_id,
                        deadline_ms=header.deadline_ms,
                    )
                    response = self._invoke_handler(handler_func, request)
                    conn.send_frame(
                        encode_message(response),
                        version=header.version,
                        request_id=header.request_id,
                        deadline_ms=0,
                    )
                except ValueError as e:
                    self._send_error_response(
                        conn,
                        "MALFORMED_REQUEST",
                        str(e),
                        version=header.version,
                        request_id=header.request_id,
                    )
                except DeadlineExceededError as e:
                    self._send_error_response(
                        conn,
                        e.code,
                        e.message,
                        version=header.version,
                        request_id=header.request_id,
                    )
                except RPCError as e:
                    self._send_error_response(
                        conn,
                        e.code,
                        e.message,
                        version=header.version,
                        request_id=header.request_id,
                    )
                    if e.close_connection:
                        break
                except Exception:
                    self._send_error_response(
                        conn,
                        "INTERNAL",
                        "Internal server error",
                        version=header.version,
                        request_id=header.request_id,
                    )
        except socket.timeout:
            pass
        except OSError:
            pass
        finally:
            conn.close()

    def shutdown(self):
        self.running = False
        if self._server_sock:
            try:
                self._server_sock.close()
            except Exception:
                pass
            self._server_sock = None
        with self._threads_lock:
            threads = list(self._threads)
            self._threads.clear()
        deadline = time.monotonic() + 1.5
        for t in threads:
            remaining = max(0.0, deadline - time.monotonic())
            t.join(timeout=min(0.2, remaining))