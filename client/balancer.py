from threading import Lock
from typing import Dict, List, Optional, Tuple
from client.circuit_breaker import BreakerState, CircuitBreaker


class LoadBalancer:
    def __init__(self, strategy: str):
        self.strategy = strategy
        # List of (instance_id, host, port, CircuitBreaker)
        self.instances: List[Tuple[str, str, int, CircuitBreaker]] = []
        self.active_attempts: Dict[str, int] = {}
        self.rr_index = 0
        self.lock = Lock()

    def get_instance_ids(self) -> List[str]:
        with self.lock:
            return [inst[0] for inst in self.instances]

    def update_instances(
        self,
        new_instances_data: List[dict],
        threshold: int,
        reset_ms: int,
        success_threshold: int,
    ) -> List[str]:
        with self.lock:
            sorted_data = sorted(new_instances_data, key=lambda x: x["instance_id"])
            existing_map = {inst[0]: inst for inst in self.instances}
            new_ids = [item["instance_id"] for item in sorted_data]
            new_id_set = set(new_ids)

            updated: List[Tuple[str, str, int, CircuitBreaker]] = []
            for item in sorted_data:
                iid = item["instance_id"]
                host = item["host"]
                port = item["port"]
                if iid in existing_map:
                    _, _, _, breaker = existing_map[iid]
                    breaker.threshold = threshold
                    breaker.reset_ms = reset_ms
                    breaker.success_threshold = success_threshold
                    updated.append((iid, host, port, breaker))
                else:
                    breaker = CircuitBreaker(threshold, reset_ms, success_threshold)
                    updated.append((iid, host, port, breaker))
                    self.active_attempts[iid] = 0

            self.active_attempts = {
                iid: count for iid, count in self.active_attempts.items() if iid in new_id_set
            }
            self.instances = updated

            if len(self.instances) > 0:
                self.rr_index %= len(self.instances)
            else:
                self.rr_index = 0

            return [inst[0] for inst in self.instances]

    def choose_instance(self) -> Optional[Tuple[str, str, int, CircuitBreaker, BreakerState]]:
        with self.lock:
            n = len(self.instances)
            if n == 0:
                return None

            if self.strategy == "round_robin":
                start_idx = self.rr_index % n
                for offset in range(n):
                    idx = (start_idx + offset) % n
                    iid, host, port, breaker = self.instances[idx]
                    active = self.active_attempts.get(iid, 0)
                    if breaker.can_attempt(active):
                        state_before = breaker.state
                        breaker.mark_attempt_started(active)
                        self.rr_index = (idx + 1) % n
                        self.active_attempts[iid] = active + 1
                        return (iid, host, port, breaker, state_before)
                return None

            if self.strategy == "least_connections":
                candidates = []
                for idx, (iid, host, port, breaker) in enumerate(self.instances):
                    active = self.active_attempts.get(iid, 0)
                    if breaker.can_attempt(active):
                        candidates.append((active, idx, iid, host, port, breaker))

                if not candidates:
                    return None

                candidates.sort(key=lambda item: (item[0], item[1]))
                active, _, iid, host, port, breaker = candidates[0]
                state_before = breaker.state
                breaker.mark_attempt_started(active)
                self.active_attempts[iid] = active + 1
                return (iid, host, port, breaker, state_before)

            return None

    def release_instance(self, instance_id: str):
        with self.lock:
            if instance_id in self.active_attempts:
                self.active_attempts[instance_id] = max(0, self.active_attempts[instance_id] - 1)