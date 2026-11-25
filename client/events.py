import json
from typing import Optional
import time
from threading import Lock

class EventLogger:
    def __init__(self, filepath: Optional[str] = None):
        self.filepath = filepath
        self.lock = Lock()
        self.start_time = time.perf_counter()

    def log(self, event_type: str, **kwargs):
        if not self.filepath:
            return
        
        t_ms = (time.perf_counter() - self.start_time) * 1000
        entry = {"t_ms": t_ms, "event": event_type, **kwargs}
        
        with self.lock:
            with open(self.filepath, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")

    def clear(self):
        if self.filepath:
            with self.lock:
                open(self.filepath, "w").close()
