import time
from enum import Enum
from threading import Lock


class BreakerState(Enum):
    CLOSED = 1
    OPEN = 2
    HALF_OPEN = 3


class CircuitBreaker:
    def __init__(self, threshold: int, reset_ms: int, success_threshold: int):
        self.threshold = threshold
        self.reset_ms = reset_ms
        self.success_threshold = success_threshold

        self.state = BreakerState.CLOSED
        self.consecutive_failures = 0
        self.successes_in_half_open = 0
        self.last_failure_time_ms = 0.0
        self.lock = Lock()

    def allow_attempt(self, active_count: int = 0) -> bool:
        return self.can_attempt(active_count)

    def can_attempt(self, active_count: int = 0) -> bool:
        with self.lock:
            now_ms = time.perf_counter() * 1000.0
            if self.state == BreakerState.CLOSED:
                return True
            if self.state == BreakerState.OPEN:
                if (now_ms - self.last_failure_time_ms) >= self.reset_ms:
                    self.state = BreakerState.HALF_OPEN
                    self.successes_in_half_open = 0
                    return active_count < 1
                return False
            if self.state == BreakerState.HALF_OPEN:
                return active_count < 1
            return False

    def mark_attempt_started(self, active_count: int = 0):
        """Transitions OPEN -> HALF_OPEN when the load balancer selects this instance."""
        with self.lock:
            now_ms = time.perf_counter() * 1000.0
            if self.state == BreakerState.OPEN and (now_ms - self.last_failure_time_ms) >= self.reset_ms:
                if active_count < 1:
                    self.state = BreakerState.HALF_OPEN
                    self.successes_in_half_open = 0

    def record_success(self):
        with self.lock:
            if self.state == BreakerState.CLOSED:
                self.consecutive_failures = 0
            elif self.state == BreakerState.HALF_OPEN:
                self.successes_in_half_open += 1
                if self.successes_in_half_open >= self.success_threshold:
                    self.state = BreakerState.CLOSED
                    self.consecutive_failures = 0

    def record_failure(self):
        with self.lock:
            self.last_failure_time_ms = time.perf_counter() * 1000.0
            if self.state == BreakerState.CLOSED:
                self.consecutive_failures += 1
                if self.consecutive_failures >= self.threshold:
                    self.state = BreakerState.OPEN
            elif self.state == BreakerState.HALF_OPEN:
                self.state = BreakerState.OPEN
                self.successes_in_half_open = 0