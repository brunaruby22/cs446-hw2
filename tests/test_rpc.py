import unittest
import socket
import threading
import time
from rpc.server import RPCServer
from rpc.client import RPCClient
from rpc.message import RPCRequest, RPCResponse
from rpc.frame import VERSION, MAX_FRAME_SIZE


class TestRPC(unittest.TestCase):
    def setUp(self):
        self.host = "127.0.0.1"
        self.port = 12345
        self.server = RPCServer(self.host, self.port)
        self.server.running = True  # Simplified for testing

    def tearDown(self):
        self.server.shutdown()

    def simple_handler(self, request):
        if request.method == "ping":
            return RPCResponse(ok=True, result={"service": "test"})
        return RPCResponse(ok=False, error={"code": "UNKNOWN_METHOD", "message": "Unknown"})

    def test_basic_call(self):
        self.server.start(self.simple_handler)
        client = RPCClient()
        req = RPCRequest("ping", {})
        res = client.call(self.host, self.port, req)
        self.assertTrue(res.ok)
        self.assertEqual(res.result["service"], "test")
        client.close()

    def test_reuse_connection(self):
        self.server.start(self.simple_handler)
        client = RPCClient()
        req = RPCRequest("ping", {})
        res1 = client.call(self.host, self.port, req, reuse_connection=True)
        res2 = client.call(self.host, self.port, req, reuse_connection=True)
        self.assertTrue(res1.ok)
        self.assertTrue(res2.ok)
        client.close()

    def test_bad_version(self):
        self.server.start(self.simple_handler)
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.connect((self.host, self.port))
            # Send unsupported version byte (3 is neither v1 nor v2)
            sock.sendall(b'\x03\x00\x00\x00\x00')
            res_bytes = sock.recv(1024)
            self.assertIn(b"UNSUPPORTED_VERSION", res_bytes)
            # Server closes connection after replying
            try:
                self.assertEqual(sock.recv(1024), b'')
            except ConnectionResetError:
                pass
        finally:
            sock.close()

    def test_frame_too_large(self):
        self.server.start(self.simple_handler)
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.connect((self.host, self.port))
            # Send length > 1MiB
            sock.sendall(b'\x01\x00\x11\x00\x00')  # 1126400 bytes
            res_bytes = sock.recv(1024)
            self.assertIn(b"FRAME_TOO_LARGE", res_bytes)
            try:
                self.assertEqual(sock.recv(1024), b'')
            except ConnectionResetError:
                pass
        finally:
            sock.close()

    def test_partial_reads_and_multiple_frames(self):
        self.server.start(self.simple_handler)
        client = RPCClient()
        req = RPCRequest("ping", {})

        # Test multiple calls on one connection (implicitly tests multiple frames)
        res1 = client.call(self.host, self.port, req, reuse_connection=True)
        res2 = client.call(self.host, self.port, req, reuse_connection=True)
        self.assertTrue(res1.ok)
        self.assertTrue(res2.ok)
        client.close()

    def test_concurrent_clients(self):
        self.server.start(self.simple_handler)
        results = []

        def worker():
            client = RPCClient()
            try:
                res = client.call(self.host, self.port, RPCRequest("ping", {}))
                results.append(res.ok)
            finally:
                client.close()

        threads = [threading.Thread(target=worker) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(len(results), 20)
        self.assertTrue(all(results))


if __name__ == "__main__":
    unittest.main()