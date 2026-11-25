import threading
import time
from typing import List, Dict, Any, Optional

class RegistryManager:
    def __init__(self, ttl_ms: int):
        self.ttl_ms = ttl_ms
        # instances: instance_id -> {service, host, port, last_seen}
        self.instances: Dict[str, Dict[str, Any]] = {}
        self.lock = threading.Lock()

    def register(self, service: str, instance_id: str, host: str, port: int) -> int:
        if not all([service, instance_id, host]):
            raise ValueError("INVALID_PARAMS")
        if not (1 <= port <= 65535):
            raise ValueError("INVALID_PARAMS")

        with self.lock:
            self.instances[instance_id] = {
                "service": service,
                "host": host,
                "port": port,
                "last_seen": time.time() * 1000
            }
        return self.ttl_ms // 3

    def heartbeat(self, instance_id: str):
        with self.lock:
            if instance_id not in self.instances:
                raise KeyError("UNKNOWN_INSTANCE")
            
            instance = self.instances[instance_id]
            if (time.time() * 1000) - instance["last_seen"] > self.ttl_ms:
                del self.instances[instance_id]
                raise KeyError("UNKNOWN_INSTANCE")
            
            instance["last_seen"] = time.time() * 1000

    def deregister(self, instance_id: str):
        with self.lock:
            self.instances.pop(instance_id, None)

    def lookup(self, service: str) -> List[Dict[str, Any]]:
        if not service:
            raise ValueError("INVALID_PARAMS")
        
        now = time.time() * 1000
        results = []
        with self.lock:
            for iid, info in self.instances.items():
                if info["service"] == service:
                    if now - info["last_seen"] <= self.ttl_ms:
                        results.append({
                            "instance_id": iid,
                            "host": info["host"],
                            "port": info["port"]
                        })
        
        # Sorted by instance_id ascending
        results.sort(key=lambda x: x["instance_id"])
        return results
