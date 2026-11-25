from typing import List, Optional
from threading import Lock
from client.circuit_breaker import CircuitBreaker, BreakerState

class LoadBalancer:
    def __init__(self, strategy: str):
        self.strategy = strategy
        self.instances = [] # List of (instance_id, host, port, CircuitBreaker)
        self.active_attempts = {} # instance_id -> count
        self.rr_index = 0
        self.lock = Lock()

    def update_instances(self, new_instances_data: List[dict], threshold: int, reset_ms: int, success_threshold: int):
        with self.lock:
            # Sort by instance_id ascending
            sorted_data = sorted(new_instances_data, key=lambda x: x['instance_id'])
            
            current_ids = {inst[0] for inst in self.instances}
            new_ids = {item['instance_id'] for item in sorted_data}
            
            # Remove gone instances
            self.instances = [inst for inst in self.instances if inst[0] in new_ids]
            self.active_attempts = {iid: count for iid, count in self.active_attempts.items() if iid in new_ids}
            
            # Add new instances
            for item in sorted_data:
                iid = item['instance_id']
                if iid not in current_ids:
                    breaker = CircuitBreaker(threshold, reset_ms, success_threshold)
                    self.instances.append((iid, item['host'], item['port'], breaker))
                    self.active_attempts[iid] = 0
            
            # Re-sort to maintain ascending instance_id
            self.instances.sort(key=lambda x: x[0])
            
            # Ensure rr_index is within bounds after instances list changes
            if len(self.instances) > 0:
                self.rr_index %= len(self.instances)
            else:
                self.rr_index = 0
            
            # Optional: if the number of instances changed, it might be a good idea to reset RR index,
            # but not strictly required by spec. Let's keep it as is to avoid jumping around.

    def choose_instance(self) -> Optional[tuple]:
        with self.lock:
            eligible = [inst for inst in self.instances if inst[3].allow_attempt()]
            if not eligible:
                return None
            
            if self.strategy == "round_robin":
                # Round robin needs to consider the whole list, but only pick eligible
                # We MUST use self.instances for RR, not the filtered 'eligible' list,
                # to ensure we cycle through all known instances.
                for i in range(len(self.instances)):
                    idx = (self.rr_index + i) % len(self.instances)
                    inst = self.instances[idx]
                    if inst[3].allow_attempt():
                        # The state check for HALF_OPEN is a restriction on concurrent attempts.
                        # If we are round-robbing, we should still try other instances if this one is saturated.
                        if inst[3].state == BreakerState.HALF_OPEN and self.active_attempts[inst[0]] >= 1:
                            continue
                        
                        self.rr_index = (idx + 1) % len(self.instances)
                        self.active_attempts[inst[0]] += 1
                        return inst
                return None

            elif self.strategy == "least_connections":
                # Eligible and if HALF_OPEN, count must be < 1
                candidates = []
                for inst in eligible:
                    iid = inst[0]
                    if inst[3].state == BreakerState.HALF_OPEN and self.active_attempts[iid] >= 1:
                        continue
                    candidates.append(inst)
                
                if not candidates:
                    return None
                
                # Pick one with minimum active_attempts. Ties broken by instance_id (implied by sorting)
                best = min(candidates, key=lambda x: self.active_attempts[x[0]])
                self.active_attempts[best[0]] += 1
                return best
            
            return None

    def release_instance(self, instance_id: str):
        with self.lock:
            if instance_id in self.active_attempts:
                self.active_attempts[instance_id] -= 1
