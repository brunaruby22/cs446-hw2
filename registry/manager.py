import threading
import time
from typing import Any, Dict, List


class RegistryManager:
    def __init__(self, ttl_ms: int):
        self.ttl_ms = ttl_ms
        # instances: instance_id -> {service, host, port, last_seen}
        self.instances: Dict[str, Dict[str, Any]] = {}
        self.lock = threading.Lock()

    def register(self, service: str, instance_id: str, host: str, port: int) -> int:
        if not service or not instance_id or not host:
            raise ValueError("INVALID_PARAMS")
        if isinstance(port, bool) or not isinstance(port, int) or not (1 <= port <= 65535):
            raise ValueError("INVALID_PARAMS")

        now_ms = time.monotonic() * 1000.0
        with self.lock:
            self.instances[instance_id] = {
                "service": service,
                "host": host,
                "port": port,
                "last_seen": now_ms,
            }
        return self.ttl_ms // 3

    def heartbeat(self, instance_id: str):
        if not instance_id:
            raise ValueError("INVALID_PARAMS")
        now_ms = time.monotonic() * 1000.0
        with self.lock:
            if instance_id not in self.instances:
                raise KeyError("UNKNOWN_INSTANCE")

            instance = self.instances[instance_id]
            if (now_ms - instance["last_seen"]) > self.ttl_ms:
                del self.instances[instance_id]
                raise KeyError("UNKNOWN_INSTANCE")

            instance["last_seen"] = now_ms

    def deregister(self, instance_id: str):
        if not instance_id:
            raise ValueError("INVALID_PARAMS")
        with self.lock:
            self.instances.pop(instance_id, None)

    def lookup(self, service: str) -> List[Dict[str, Any]]:
        if not service:
            raise ValueError("INVALID_PARAMS")

        now_ms = time.monotonic() * 1000.0
        results = []
        with self.lock:
            for iid, info in self.instances.items():
                if info["service"] == service:
                    if (now_ms - info["last_seen"]) <= self.ttl_ms:
                        results.append(
                            {
                                "instance_id": iid,
                                "host": info["host"],
                                "port": info["port"],
                            }
                        )

        results.sort(key=lambda x: x["instance_id"])
        return results