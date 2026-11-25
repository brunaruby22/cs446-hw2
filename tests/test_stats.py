import unittest
import socket
import threading
import time
import json
from rpc.client import RPCClient
from rpc.message import RPCRequest, RPCResponse
from services.stats.__main__ import handle_request

class TestStatsHandler(unittest.TestCase):
    def test_ping(self):
        req = RPCRequest("ping", {})
        res = handle_request(req, "127.0.0.1:9000", 0)
        self.assertTrue(res.ok)
        self.assertEqual(res.result["service"], "stats")
        self.assertEqual(res.result["instance_id"], "127.0.0.1:9000")

    def test_compute_sum(self):
        req = RPCRequest("stats.compute", {"op": "sum", "values": [1, 2, 3.5]})
        res = handle_request(req, "127.0.0.1:9000", 0)
        self.assertTrue(res.ok)
        self.assertEqual(res.result["value"], 6.5)

    def test_compute_avg(self):
        req = RPCRequest("stats.compute", {"op": "avg", "values": [1, 2, 3]})
        res = handle_request(req, "127.0.0.1:9000", 0)
        self.assertTrue(res.ok)
        self.assertEqual(res.result["value"], 2.0)

    def test_compute_min(self):
        req = RPCRequest("stats.compute", {"op": "min", "values": [10, 2, 5]})
        res = handle_request(req, "127.0.0.1:9000", 0)
        self.assertTrue(res.ok)
        self.assertEqual(res.result["value"], 2)

    def test_compute_max(self):
        req = RPCRequest("stats.compute", {"op": "max", "values": [10, 2, 5]})
        res = handle_request(req, "127.0.0.1:9000", 0)
        self.assertTrue(res.ok)
        self.assertEqual(res.result["value"], 10)

    def test_compute_multiply(self):
        req = RPCRequest("stats.compute", {"op": "multiply", "values": [2, 3, 4]})
        res = handle_request(req, "127.0.0.1:9000", 0)
        self.assertTrue(res.ok)
        self.assertEqual(res.result["value"], 24)

    def test_invalid_op(self):
        req = RPCRequest("stats.compute", {"op": "modulo", "values": [1, 2]})
        res = handle_request(req, "127.0.0.1:9000", 0)
        self.assertFalse(res.ok)
        self.assertEqual(res.error["code"], "INVALID_PARAMS")

    def test_empty_values(self):
        req = RPCRequest("stats.compute", {"op": "sum", "values": []})
        res = handle_request(req, "127.0.0.1:9000", 0)
        self.assertFalse(res.ok)
        self.assertEqual(res.error["code"], "INVALID_PARAMS")

    def test_non_number_values(self):
        req = RPCRequest("stats.compute", {"op": "sum", "values": [1, "2"]})
        res = handle_request(req, "127.0.0.1:9000", 0)
        self.assertFalse(res.ok)
        self.assertEqual(res.error["code"], "INVALID_PARAMS")

    def test_boolean_values_rejected(self):
        # Python's isinstance(True, int) is True, so we must check this explicitly
        req = RPCRequest("stats.compute", {"op": "sum", "values": [1, True]})
        res = handle_request(req, "127.0.0.1:9000", 0)
        self.assertFalse(res.ok)
        self.assertEqual(res.error["code"], "INVALID_PARAMS")

    def test_result_not_finite(self):
        # Multiply very large numbers to get infinity
        req = RPCRequest("stats.compute", {"op": "multiply", "values": [1e308, 10.0]})
        res = handle_request(req, "127.0.0.1:9000", 0)
        self.assertFalse(res.ok)
        self.assertEqual(res.error["code"], "RESULT_NOT_FINITE")

    def test_unknown_method(self):
        req = RPCRequest("unknown.method", {})
        res = handle_request(req, "127.0.0.1:9000", 0)
        self.assertFalse(res.ok)
        self.assertEqual(res.error["code"], "UNKNOWN_METHOD")

if __name__ == "__main__":
    unittest.main()
