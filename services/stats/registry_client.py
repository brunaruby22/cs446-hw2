import threading
import time
import logging
from typing import Optional
from rpc.client import RPCClient
from rpc.message import RPCRequest, RPCResponse

class RegistryClient:
    def __init__(self, registry_host: str, registry_port: int, 
                 instance_id: str, advertise_host: str, advertise_port: int):
        self.registry_host = registry_host
        self.registry_port = registry_port
        self.instance_id = instance_id
        self.advertise_host = advertise_host
        self.advertise_port = advertise_port
        
        self.heartbeat_interval_ms = 0
        self.running = False
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()

    def register(self) -> bool:
        client = RPCClient()
        # registry.register(service, instance_id, host, port)
        response = client.call(
            self.registry_host, 
            self.registry_port, 
            "registry.register", 
            {"service": "stats", "instance_id": self.instance_id, 
             "host": self.advertise_host, "port": self.advertise_port}
        )
        
        if response.ok:
            self.heartbeat_interval_ms = response.result.get("heartbeat_interval_ms", 0)
            return True
        return False

    def heartbeat(self) -> bool:
        client = RPCClient()
        response = client.call(
            self.registry_host, 
            self.registry_port, 
            "registry.heartbeat", 
            {"instance_id": self.instance_id}
        )
        if response.ok:
            return True
        if response.error and response.error.get("code") == "UNKNOWN_INSTANCE":
            return False # Signal need to re-register
        return True # Other errors (INTERNAL etc) just retry heartbeat next time

    def start(self):
        self.running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop_event.is_set():
            if not self.running:
                # Initial registration or re-registration after UNKNOWN_INSTANCE
                if self.register():
                    self.running = True
                else:
                    time.sleep(1.0)
                    continue
            
            # Heartbeat
            if not self.heartbeat():
                self.running = False # Trigger re-registration
                continue
            
            # Sleep for the interval
            time.sleep(self.heartbeat_interval_ms / 1000.0)

    def stop(self):
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=1.0)
        
        # Deregister
        try:
            client = RPCClient()
            client.call(
                self.registry_host, 
                self.registry_port, 
                "registry.deregister", 
                {"instance_id": self.instance_id}
            )
        except Exception:
            pass
