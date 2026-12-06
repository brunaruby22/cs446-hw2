import threading
import time
from typing import Optional
from rpc.client import RPCClient


class RegistryClient:
    def __init__(
        self,
        registry_host: str,
        registry_port: int,
        instance_id: str,
        advertise_host: str,
        advertise_port: int,
    ):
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
        try:
            with RPCClient() as client:
                response = client.call(
                    self.registry_host,
                    self.registry_port,
                    "registry.register",
                    {
                        "service": "stats",
                        "instance_id": self.instance_id,
                        "host": self.advertise_host,
                        "port": self.advertise_port,
                    },
                    timeout_ms=1000,
                )
        except Exception:
            return False

        if response.ok and isinstance(response.result, dict):
            interval = response.result.get("heartbeat_interval_ms", 0)
            if isinstance(interval, int) and not isinstance(interval, bool) and interval > 0:
                self.heartbeat_interval_ms = interval
            else:
                self.heartbeat_interval_ms = 2000
            return True
        return False

    def heartbeat(self) -> bool:
        try:
            with RPCClient() as client:
                response = client.call(
                    self.registry_host,
                    self.registry_port,
                    "registry.heartbeat",
                    {"instance_id": self.instance_id},
                    timeout_ms=1000,
                )
        except Exception:
            return True

        if response.ok:
            return True
        if response.error and response.error.get("code") == "UNKNOWN_INSTANCE":
            return False
        return True

    def start(self):
        self.running = False
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop_event.is_set():
            if not self.running:
                if self.register():
                    self.running = True
                else:
                    self._stop_event.wait(timeout=1.0)
                    continue

            if not self.heartbeat():
                self.running = False
                continue

            sleep_sec = (self.heartbeat_interval_ms / 1000.0) if self.heartbeat_interval_ms > 0 else 1.0
            self._stop_event.wait(timeout=sleep_sec)

    def stop(self):
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=0.5)

        def _do_deregister():
            try:
                with RPCClient() as client:
                    client.call(
                        self.registry_host,
                        self.registry_port,
                        "registry.deregister",
                        {"instance_id": self.instance_id},
                        timeout_ms=1000,
                    )
            except Exception:
                pass

        dereg_thread = threading.Thread(target=_do_deregister, daemon=True)
        dereg_thread.start()
        dereg_thread.join(timeout=1.0)