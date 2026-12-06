import json
import time
from threading import Lock
from typing import Optional


class EventLogger:
    def __init__(self, filepath: Optional[str] = None):
        self.filepath = filepath
        self.lock = Lock()
        self.start_time = time.perf_counter()

    def clear(self):
        if not self.filepath:
            return
        with self.lock:
            with open(self.filepath, "w", encoding="utf-8"):
                pass

    def log(self, event_type: str, **kwargs):
        if not self.filepath:
            return

        t_ms = round((time.perf_counter() - self.start_time) * 1000.0, 3)
        entry = {"t_ms": t_ms, "event": event_type}
        for k, v in kwargs.items():
            if k == "from_":
                entry["from"] = v
            else:
                entry[k] = v

        line = json.dumps(entry, allow_nan=False) + "\n"
        with self.lock:
            with open(self.filepath, "a", encoding="utf-8") as f:
                f.write(line)
                f.flush()