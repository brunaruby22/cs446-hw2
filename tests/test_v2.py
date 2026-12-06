import json
import os
import socket
import struct
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace

from client.manager import ClientManager
from rpc.frame import VERSION_1, VERSION_2, pack_frame
from rpc.message import RPCRequest, RPCResponse
from rpc.server import RPCServer
from services.stats.__main__ import handle_request as stats_handle_request


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TestProtocolV2(unittest.TestCase):
    def test_v2_frame_roundtrip_and_request_id_mismatch(self):
        port = find_free_port()
        server = RPCServer("127.0.0.1", port)

        def handler(req: RPCRequest) -> RPCResponse:
            if req.method == "echo":
                return RPCResponse(
                    ok=True,
                    result={"got": req.params, "rid": req.request_id, "dl": req.deadline_ms},
                )
            return RPCResponse(ok=False, error={"code": "UNKNOWN_METHOD", "message": "Unknown"})

        server.start(handler)
        try:
            # 1) Valid v2 frame with request_id=42 and deadline_ms=1500
            raw_req = pack_frame(
                json.dumps({"method": "echo", "params": {"x": 7}}).encode("utf-8"),
                version=VERSION_2,
                request_id=42,
                deadline_ms=1500,
            )
            self.assertEqual(len(raw_req), 17 + len(json.dumps({"method": "echo", "params": {"x": 7}})))

            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(2.0)
                sock.connect(("127.0.0.1", port))
                sock.sendall(raw_req)

                hdr = b""
                while len(hdr) < 17:
                    chunk = sock.recv(17 - len(hdr))
                    self.assertTrue(chunk)
                    hdr += chunk
                resp_ver, resp_len, resp_rid, resp_dl = struct.unpack(">BIQI", hdr)
                self.assertEqual(resp_ver, VERSION_2)
                self.assertEqual(resp_rid, 42)
                self.assertEqual(resp_dl, 0)

                body = b""
                while len(body) < resp_len:
                    chunk = sock.recv(resp_len - len(body))
                    self.assertTrue(chunk)
                    body += chunk
                payload = json.loads(body.decode("utf-8"))
                self.assertTrue(payload["ok"])
                self.assertEqual(payload["result"]["rid"], 42)
                self.assertEqual(payload["result"]["dl"], 1500)

            # 2) Client rejects v1 server response with UNSUPPORTED_VERSION
            v1_port = find_free_port()
            v1_server = RPCServer("127.0.0.1", v1_port)

            def v1_handler(req: RPCRequest) -> RPCResponse:
                # Force response back over v1 frame manually via raw socket test below
                return RPCResponse(ok=True, result={})

            # Start a tiny raw socket server that replies with a v1 frame to a v2 request
            stop_evt = threading.Event()
            raw_srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            raw_srv.bind(("127.0.0.1", v1_port))
            raw_srv.listen(4)
            raw_srv.settimeout(0.2)

            def serve_v1_reply():
                while not stop_evt.is_set():
                    try:
                        c, _ = raw_srv.accept()
                    except socket.timeout:
                        continue
                    except OSError:
                        break
                    with c:
                        c.settimeout(1.0)
                        _ = c.recv(1024)
                        resp_body = json.dumps({"ok": True, "result": {"value": 1}}).encode("utf-8")
                        v1_frame = pack_frame(resp_body, version=VERSION_1)
                        c.sendall(v1_frame)

            t = threading.Thread(target=serve_v1_reply, daemon=True)
            t.start()
            try:
                from rpc.client import RPCClient

                with RPCClient() as rpc:
                    res = rpc.call("127.0.0.1", v1_port, "stats.compute", {"op": "sum", "values": [1, 2]}, timeout_ms=1000)
                self.assertFalse(res.ok)
                self.assertEqual(res.error["code"], "UNSUPPORTED_VERSION")
            finally:
                stop_evt.set()
                raw_srv.close()
                t.join(timeout=1.0)
                v1_server.shutdown()
        finally:
            server.shutdown()

    def test_stats_deadline_exceeded_when_delay_exceeds_deadline(self):
        req = RPCRequest(
            method="stats.compute",
            params={"op": "sum", "values": [1, 2, 3]},
            version=VERSION_2,
            request_id=99,
            deadline_ms=50,
        )
        start = time.monotonic()
        resp = stats_handle_request(req, instance_id="inst-1", delay_ms=200, arrived_monotonic=start)
        self.assertFalse(resp.ok)
        self.assertEqual(resp.error["code"], "DEADLINE_EXCEEDED")
        self.assertEqual(resp.request_id, 99)
        self.assertEqual(resp.version, VERSION_2)

    def test_client_deadline_and_event_log_fields(self):
        # Start a mock registry returning 1 slow stats instance
        reg_port = find_free_port()
        stats_port = find_free_port()
        stop_evt = threading.Event()

        def run_rpc_stub(port, fn):
            srv = RPCServer("127.0.0.1", port)
            srv.start(fn)
            return srv

        def reg_fn(req: RPCRequest) -> RPCResponse:
            if req.method == "registry.lookup":
                return RPCResponse(
                    ok=True,
                    result={
                        "instances": [
                            {"instance_id": "s1", "host": "127.0.0.1", "port": stats_port}
                        ]
                    },
                )
            return RPCResponse(ok=True, result={})

        def stats_fn(req: RPCRequest) -> RPCResponse:
            time.sleep(0.15)
            return RPCResponse(ok=True, result={"value": 6.0, "instance_id": "s1"})

        reg_srv = run_rpc_stub(reg_port, reg_fn)
        stats_srv = run_rpc_stub(stats_port, stats_fn)

        with tempfile.NamedTemporaryFile(mode="w+", delete=False, suffix=".jsonl") as tf:
            events_path = tf.name

        try:
            args = SimpleNamespace(
                registry=f"127.0.0.1:{reg_port}",
                strategy="round_robin",
                timeout_ms=1000,
                deadline_ms=60,
                max_retries=1,
                base_delay_ms=50,
                breaker_threshold=3,
                breaker_reset_ms=5000,
                breaker_successes=2,
                refresh_ms=5000,
                events=events_path,
            )
            mgr = ClientManager(args)
            try:
                res = mgr.execute_request("sum", [1, 2, 3], request_num=1, request_id=777)
                self.assertFalse(res["ok"])
                self.assertEqual(res["error"]["code"], "DEADLINE_EXCEEDED")
            finally:
                mgr.stop()

            with open(events_path, "r", encoding="utf-8") as f:
                lines = [json.loads(line) for line in f if line.strip()]
            attempt_events = [e for e in lines if e.get("event") == "attempt"]
            self.assertTrue(len(attempt_events) >= 1)
            self.assertEqual(attempt_events[0].get("request_id"), 777)
            self.assertIn("deadline_ms", attempt_events[0])
        finally:
            stop_evt.set()
            stats_srv.shutdown()
            reg_srv.shutdown()
            if os.path.exists(events_path):
                os.remove(events_path)


if __name__ == "__main__":
    unittest.main()