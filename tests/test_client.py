import unittest
from client.manager import ClientManager
import argparse
import os
import json
import threading
import time

class MockArgs:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)

class TestClient(unittest.TestCase):
    def test_manager_init(self):
        args = MockArgs(
            registry="127.0.0.1:8000",
            strategy="round_robin",
            timeout_ms=2000,
            max_retries=3,
            base_delay_ms=100,
            breaker_threshold=3,
            breaker_reset_ms=5000,
            breaker_successes=2,
            refresh_ms=1000,
            events=None
        )
        manager = ClientManager(args)
        self.assertTrue(manager.running)
        manager.stop()

    def test_circuit_breaker_transitions(self):
        from client.circuit_breaker import CircuitBreaker, BreakerState
        cb = CircuitBreaker(threshold=2, reset_ms=100, success_threshold=1)
        
        # CLOSED -> CLOSED
        cb.record_failure()
        self.assertEqual(cb.state, BreakerState.CLOSED)
        
        # CLOSED -> OPEN
        cb.record_failure()
        self.assertEqual(cb.state, BreakerState.OPEN)
        
        # OPEN -> HALF_OPEN (after time)
        time.sleep(0.15)
        self.assertTrue(cb.allow_attempt())
        self.assertEqual(cb.state, BreakerState.HALF_OPEN)
        
        # HALF_OPEN -> CLOSED
        cb.record_success()
        self.assertEqual(cb.state, BreakerState.CLOSED)

if __name__ == "__main__":
    unittest.main()
