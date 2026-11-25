import socket
import threading
import logging
from typing import Callable
from rpc.connection import RPCConnection
from rpc.frame import RPCError, pack_frame
from rpc.message import decode_request, RPCRequest, RPCResponse, encode_message

class RPCServer:
    def __init__(self, host: str, port: int):
        self.host = host
        self.port = port
        self.running = False
        self._server_sock = None
        self._threads = []
        self.ready_callback = None

    def start(self, handler_func: Callable[[RPCRequest], RPCResponse]):
        self.running = True
        self._server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server_sock.bind((self.host, self.port))
        self._server_sock.listen(128)
        self._server_sock.settimeout(1.0)

        if self.ready_callback:
            self.ready_callback()

        def accept_loop():
            while self.running:
                try:
                    conn, addr = self._server_sock.accept()
                    t = threading.Thread(target=self._handle_client, args=(conn, handler_func))
                    t.start()
                    self._threads.append(t)
                except socket.timeout:
                    continue
                except Exception:
                    if self.running:
                        logging.exception("Accept error")
                    break

        threading.Thread(target=accept_loop, daemon=True).start()

    def _handle_client(self, sock: socket.socket, handler_func: Callable[[RPCRequest], RPCResponse]):
        conn = RPCConnection(sock)
        try:
            while self.running:
                try:
                    sock.settimeout(30.0)
                    body = conn.recv_frame()
                    if body is None:
                        break
                    
                    try:
                        request = decode_request(body)
                        response = handler_func(request)
                        conn.send_frame(encode_message(response))
                    except ValueError:
                        response = RPCResponse(ok=False, error={"code": "MALFORMED_REQUEST", "message": "Invalid request"})
                        conn.send_frame(encode_message(response))
                    except RPCError as e:
                        response = RPCResponse(ok=False, error={"code": e.code, "message": e.message})
                        conn.send_frame(encode_message(response))
                        if e.close_connection:
                            break
                    except Exception:
                        response = RPCResponse(ok=False, error={"code": "INTERNAL", "message": "Internal server error"})
                        conn.send_frame(encode_message(response))
                except (RPCError, ValueError) as e:
                    # This handles header errors from recv_frame/unpack_header
                    if isinstance(e, RPCError):
                        response = RPCResponse(ok=False, error={"code": e.code, "message": e.message})
                        conn.send_frame(encode_message(response))
                        if e.close_connection:
                            break
                    else:
                        # If it's a regular ValueError from frame reading, treat as MALFORMED or just close
                        break
                except socket.timeout:
                    break
                except Exception:
                    break
        finally:
            conn.close()

    def shutdown(self):
        self.running = False
        if self._server_sock:
            self._server_sock.close()
        for t in self._threads:
            t.join(timeout=0.1)
