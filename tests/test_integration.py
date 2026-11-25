import unittest
import subprocess
import time
import json
import socket
import os
from typing import List

class TestIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Configuration
        cls.registry_host = "127.0.0.1"
        cls.registry_port = 8000
        cls.stats_port1 = 9001
        cls.stats_port2 = 9002
        
        # 1. Start Registry
        cls.registry_proc = subprocess.Popen(
            ["python", "-m", "registry", "--host", cls.registry_host, "--port", str(cls.registry_port)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        cls._wait_for_ready(cls.registry_proc)

        # 2. Start Stats Instance 1
        cls.stats_proc1 = subprocess.Popen(
            ["python", "-m", "services.stats", "--registry", f"{cls.registry_host}:{cls.registry_port}", 
             "--port", str(cls.stats_port1), "--advertise-port", str(cls.stats_port1), "--id", "s1"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        cls._wait_for_ready(cls.stats_proc1)
        time.sleep(0.5)

        # 3. Start Stats Instance 2
        cls.stats_proc2 = subprocess.Popen(
            ["python", "-m", "services.stats", "--registry", f"{cls.registry_host}:{cls.registry_port}", 
             "--port", str(cls.stats_port2), "--advertise-port", str(cls.stats_port2), "--id", "s2"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        cls._wait_for_ready(cls.stats_proc2)
        
        # Ensure both are registered by doing a lookup before proceeding to tests
        time.sleep(2.0) # Simple wait for registrations to propagate

    @classmethod
    def tearDownClass(cls):
        cls.stats_proc1.terminate()
        cls.stats_proc2.terminate()
        cls.registry_proc.terminate()
        cls.stats_proc1.wait()
        cls.stats_proc2.wait()
        cls.registry_proc.wait()

    @staticmethod
    def _wait_for_ready(proc):
        # Wait for "READY" in stdout
        # We use a small timeout to avoid hanging forever
        start = time.time()
        while time.time() - start < 5:
            line = proc.stdout.readline()
            if line and "READY" in line:
                return
        raise TimeoutError(f"Process {proc.pid} did not become READY in time")

    def run_client_call(self, op: str, values: List[float], **kwargs):
        cmd = ["python", "-m", "client", "call", "--registry", f"{self.registry_host}:{self.registry_port}", op]
        for k, v in kwargs.items():
            # Replace underscores with hyphens for CLI flags
            flag = f"--{k.replace('_', '-')}"
            cmd.extend([flag, str(v)])
        cmd.extend(map(str, values))
        
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0 and not proc.stdout:
            raise RuntimeError(f"Client call failed: {proc.stderr}")
        return json.loads(proc.stdout)

    def run_client_load(self, op: str, values: List[float], **kwargs):
        cmd = ["python", "-m", "client", "load", "--registry", f"{self.registry_host}:{self.registry_port}", op]
        for k, v in kwargs.items():
            # Replace underscores with hyphens for CLI flags
            flag = f"--{k.replace('_', '-')}"
            cmd.extend([flag, str(v)])
        cmd.extend(map(str, values))
        
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"Client load failed: {proc.stderr}")
        return json.loads(proc.stdout)

    def test_e2e_single_call(self):
        # Verify a basic computation works
        res = self.run_client_call("sum", [1.0, 2.0, 3.0])
        self.assertTrue(res["ok"])
        self.assertEqual(res["value"], 6.0)
        self.assertIn("instance_id", res)

    def test_e2e_load_balancing(self):
        # Run load with several requests and verify multiple instances are used
        # Use a high number of requests and a long refresh to avoid frequent lookups resetting index
        res = self.run_client_load("sum", [1.0, 1.0], requests=100, concurrency=1, refresh_ms=10000)
        self.assertEqual(res["succeeded"], 100)
        self.assertTrue(len(res["per_instance"]) >= 2, f"Expected at least 2 instances, got {list(res['per_instance'].keys())}")

    def test_z_e2e_failover_and_recovery(self):
        # 1. Verify both are working
        res1 = self.run_client_load("sum", [1.0], requests=10)
        self.assertEqual(res1["succeeded"], 10)

        # 2. Kill one instance
        self.stats_proc1.terminate()
        self.stats_proc1.wait()
        
        # Small delay for registry to potentially notice or client to hit timeout
        time.sleep(0.5)

        # 3. Run load - should still succeed via the other instance (retries/failover)
        res2 = self.run_client_load("sum", [1.0], requests=10, max_retries=5)
        self.assertEqual(res2["succeeded"], 10)
        
        # Check that failures were recorded for the dead instance but retried successfully
        # The dead instance should appear in per_instance with some failures
        self.assertTrue(any(v["failed"] > 0 for v in res2["per_instance"].values()))

if __name__ == "__main__":
    unittest.main()
