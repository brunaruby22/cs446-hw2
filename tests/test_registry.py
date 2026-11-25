import unittest
import socket
import threading
import time
import sys
from rpc.client import RPCClient
from rpc.message import RPCResponse

class TestRegistry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Start registry in a background thread
        cls.host = "127.0.0.1"
        cls.port = 8005
        cls.ttl_ms = 2000
        
        # We'll use the main function from server.py
        from registry.server import main
        import registry.server
        
        # Patch sys.argv to set our test port/ttl
        import sys
        original_argv = sys.argv
        sys.argv = ["python", "--host", cls.host, "--port", str(cls.port), "--ttl-ms", str(cls.ttl_ms)]
        
        cls.server_thread = threading.Thread(target=main, daemon=True)
        cls.server_thread.start()
        
        # Wait for READY
        # Since we can't easily capture stdout of the thread, we'll just wait a bit and try a ping
        timeout = 5
        start_time = time.time()
        while time.time() - start_time < timeout:
            try:
                with RPCClient(cls.host, cls.port) as client:
                    resp = client.call("ping", {})
                    if resp.ok:
                        break
            except Exception:
                pass
            time.sleep(0.2)
        
        sys.argv = original_argv

    def test_ping(self):
        with RPCClient(self.host, self.port) as client:
            resp = client.call("ping", {})
            self.assertTrue(resp.ok)
            self.assertEqual(resp.result["service"], "registry")

    def test_register_and_lookup(self):
        with RPCClient(self.host, self.port) as client:
            # Use a unique service name to avoid collisions with other tests
            resp = client.call("registry.register", {
                "service": "stats-unique",
                "instance_id": "test-unique",
                "host": "127.0.0.1",
                "port": 9005
            })
            self.assertTrue(resp.ok)
            self.assertEqual(resp.result["heartbeat_interval_ms"], self.ttl_ms // 3)

            # Lookup using the unique service name
            resp = client.call("registry.lookup", {"service": "stats-unique"})
            self.assertTrue(resp.ok)
            self.assertEqual(len(resp.result["instances"]), 1)
            self.assertEqual(resp.result["instances"][0]["instance_id"], "test-unique")

    def test_heartbeat(self):
        with RPCClient(self.host, self.port) as client:
            client.call("registry.register", {
                "service": "stats", "instance_id": "hb-1", "host": "127.0.0.1", "port": 9002
            })
            # Heartbeat
            resp = client.call("registry.heartbeat", {"instance_id": "hb-1"})
            self.assertTrue(resp.ok)

    def test_expiry(self):
        with RPCClient(self.host, self.port) as client:
            client.call("registry.register", {
                "service": "stats", "instance_id": "exp-1", "host": "127.0.0.1", "port": 9003
            })
            
            # Immediate lookup
            resp = client.call("registry.lookup", {"service": "stats"})
            instances = [i["instance_id"] for i in resp.result["instances"]]
            self.assertIn("exp-1", instances)
            
            # Wait for TTL + buffer
            time.sleep((self.ttl_ms + 500) / 1000.0)
            
            # Lookup should no longer show it
            resp = client.call("registry.lookup", {"service": "stats"})
            instances = [i["instance_id"] for i in resp.result["instances"]]
            self.assertNotIn("exp-1", instances)
            
            # Heartbeat should return UNKNOWN_INSTANCE
            resp = client.call("registry.heartbeat", {"instance_id": "exp-1"})
            self.assertFalse(resp.ok)
            self.assertEqual(resp.error["code"], "UNKNOWN_INSTANCE")

    def test_deregister(self):
        with RPCClient(self.host, self.port) as client:
            client.call("registry.register", {
                "service": "stats", "instance_id": "dr-1", "host": "127.0.0.1", "port": 9004
            })
            resp = client.call("registry.deregister", {"instance_id": "dr-1"})
            self.assertTrue(resp.ok)
            
            resp = client.call("registry.lookup", {"service": "stats"})
            instances = [i["instance_id"] for i in resp.result["instances"]]
            self.assertNotIn("dr-1", instances)

    def test_invalid_params(self):
        with RPCClient(self.host, self.port) as client:
            # Missing service in register
            resp = client.call("registry.register", {"instance_id": "test", "host": "h", "port": 1})
            self.assertFalse(resp.ok)
            self.assertEqual(resp.error["code"], "INVALID_PARAMS")
            
            # Invalid port
            resp = client.call("registry.register", {
                "service": "s", "instance_id": "i", "host": "h", "port": 70000
            })
            self.assertFalse(resp.ok)
            self.assertEqual(resp.error["code"], "INVALID_PARAMS")

if __name__ == "__main__":
    unittest.main()
