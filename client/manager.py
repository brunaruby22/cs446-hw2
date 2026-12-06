import math
import threading
import time
from typing import Any, Dict, List, Optional
from client.balancer import LoadBalancer
from client.circuit_breaker import BreakerState
from client.events import EventLogger
from rpc.client import RPCClient

RETRYABLE_CODES = {"INTERNAL", "TIMEOUT", "CONNECTION_ERROR", "PROTOCOL_ERROR", "NO_INSTANCES"}
BREAKER_FAILURE_CODES = {"TIMEOUT", "CONNECTION_ERROR", "PROTOCOL_ERROR", "INTERNAL"}


class ClientManager:
    def __init__(self, args):
        self.args = args
        self.deadline_ms_cfg = getattr(args, "deadline_ms", 5000)
        self.logger = EventLogger(args.events)
        self.logger.clear()
        self.balancer = LoadBalancer(args.strategy)

        if ":" not in args.registry:
            raise ValueError("--registry must be HOST:PORT")
        self.registry_host, port_str = args.registry.rsplit(":", 1)
        self.registry_port = int(port_str)

        self._has_logged_instances = False
        self._last_logged_ids: Optional[List[str]] = None
        self._req_id_lock = threading.Lock()
        self._next_req_id = 1

        self._do_lookup()

        self.running = True
        self._stop_event = threading.Event()
        self.refresh_thread = threading.Thread(target=self._refresh_loop, daemon=True)
        self.refresh_thread.start()

    def _allocate_request_id(self) -> int:
        with self._req_id_lock:
            rid = self._next_req_id
            self._next_req_id += 1
            return rid

    def _refresh_loop(self):
        interval_sec = max(0.01, self.args.refresh_ms / 1000.0)
        while not self._stop_event.is_set() and self.running:
            self._stop_event.wait(timeout=interval_sec)
            if self._stop_event.is_set() or not self.running:
                break
            self._do_lookup()

    def _do_lookup(self):
        try:
            with RPCClient() as client:
                res = client.call(
                    self.registry_host,
                    self.registry_port,
                    "registry.lookup",
                    {"service": "stats"},
                    timeout_ms=min(self.args.timeout_ms, 2000),
                )
            if res.ok and isinstance(res.result, dict):
                instances = res.result.get("instances", [])
                ids = self.balancer.update_instances(
                    instances,
                    self.args.breaker_threshold,
                    self.args.breaker_reset_ms,
                    self.args.breaker_successes,
                )
                if not self._has_logged_instances or ids != self._last_logged_ids:
                    self._has_logged_instances = True
                    self._last_logged_ids = list(ids)
                    self.logger.log("instances", ids=ids)
        except Exception:
            pass

    def _remaining_deadline_ms(self, start_request_perf: float) -> Optional[float]:
        if self.deadline_ms_cfg <= 0:
            return None
        elapsed_ms = (time.perf_counter() - start_request_perf) * 1000.0
        return self.deadline_ms_cfg - elapsed_ms

    def _wire_deadline_ms(self, remaining_ms: Optional[float]) -> int:
        if remaining_ms is None:
            return 0
        return max(1, math.floor(remaining_ms))

    def _record_breaker_after_attempt(
        self,
        breaker,
        iid: str,
        state_before_attempt: BreakerState,
        outcome: str,  # "success" | "failure" | "neutral"
    ):
        if outcome == "neutral":
            return
        with breaker.lock:
            if breaker.state != state_before_attempt:
                return
            old_state = breaker.state
            if outcome == "success":
                if breaker.state == BreakerState.CLOSED:
                    breaker.consecutive_failures = 0
                elif breaker.state == BreakerState.HALF_OPEN:
                    breaker.successes_in_half_open += 1
                    if breaker.successes_in_half_open >= breaker.success_threshold:
                        breaker.state = BreakerState.CLOSED
                        breaker.consecutive_failures = 0
            elif outcome == "failure":
                breaker.last_failure_time_ms = time.perf_counter() * 1000.0
                if breaker.state == BreakerState.CLOSED:
                    breaker.consecutive_failures += 1
                    if breaker.consecutive_failures >= breaker.threshold:
                        breaker.state = BreakerState.OPEN
                elif breaker.state == BreakerState.HALF_OPEN:
                    breaker.state = BreakerState.OPEN
                    breaker.successes_in_half_open = 0
            new_state = breaker.state

        if old_state != new_state:
            self.logger.log(
                "breaker",
                instance_id=iid,
                from_=old_state.name,
                to=new_state.name,
            )

    def execute_request(
        self,
        op: str,
        values: List[float],
        request_num: int,
        request_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        req_id = request_id if request_id is not None else self._allocate_request_id()
        start_request_perf = time.perf_counter()
        attempt_num = 0
        last_error = {"code": "INTERNAL", "message": "Request failed"}
        attempts_log: List[Dict[str, Any]] = []

        while attempt_num < (1 + self.args.max_retries):
            rem_ms = self._remaining_deadline_ms(start_request_perf)
            if rem_ms is not None and rem_ms <= 0:
                last_error = {"code": "DEADLINE_EXCEEDED", "message": "Deadline exceeded"}
                break

            attempt_num += 1
            wire_deadline = self._wire_deadline_ms(rem_ms)
            attempt_timeout_ms = (
                self.args.timeout_ms
                if rem_ms is None
                else max(1, min(self.args.timeout_ms, math.floor(rem_ms)))
            )

            chosen = self.balancer.choose_instance()
            if not chosen:
                self.logger.log(
                    "attempt",
                    request=request_num,
                    attempt=attempt_num,
                    instance_id=None,
                    request_id=req_id,
                    deadline_ms=wire_deadline,
                )
                last_error = {"code": "NO_INSTANCES", "message": "No eligible instances"}
                self.logger.log(
                    "result",
                    request=request_num,
                    attempt=attempt_num,
                    instance_id=None,
                    request_id=req_id,
                    ok=False,
                    code="NO_INSTANCES",
                    latency_ms=0.0,
                )
                attempts_log.append({"instance_id": None, "ok": False, "code": "NO_INSTANCES"})

                if "NO_INSTANCES" not in RETRYABLE_CODES or attempt_num >= (1 + self.args.max_retries):
                    break

                delay_ms = self.args.base_delay_ms * (2 ** (attempt_num - 1))
                rem_after = self._remaining_deadline_ms(start_request_perf)
                if rem_after is not None and delay_ms >= rem_after:
                    last_error = {"code": "DEADLINE_EXCEEDED", "message": "Deadline exceeded"}
                    break

                self.logger.log(
                    "backoff",
                    request=request_num,
                    next_attempt=attempt_num + 1,
                    delay_ms=delay_ms,
                )
                time.sleep(delay_ms / 1000.0)
                continue

            iid, host, port, breaker, state_before = chosen
            attempt_start = time.perf_counter()
            self.logger.log(
                "attempt",
                request=request_num,
                attempt=attempt_num,
                instance_id=iid,
                request_id=req_id,
                deadline_ms=wire_deadline,
            )

            try:
                with RPCClient() as rpc:
                    res = rpc.call(
                        host,
                        port,
                        "stats.compute",
                        {"op": op, "values": values},
                        timeout_ms=attempt_timeout_ms,
                        request_id=req_id,
                        deadline_ms=wire_deadline,
                    )
                latency_ms = round((time.perf_counter() - attempt_start) * 1000.0, 3)

                rem_after_call = self._remaining_deadline_ms(start_request_perf)
                if res.ok:
                    if rem_after_call is not None and rem_after_call <= 0:
                        self.balancer.release_instance(iid)
                        self._record_breaker_after_attempt(breaker, iid, state_before, "neutral")
                        self.logger.log(
                            "result",
                            request=request_num,
                            attempt=attempt_num,
                            instance_id=iid,
                            request_id=req_id,
                            ok=False,
                            code="DEADLINE_EXCEEDED",
                            latency_ms=latency_ms,
                        )
                        attempts_log.append(
                            {"instance_id": iid, "ok": False, "code": "DEADLINE_EXCEEDED"}
                        )
                        last_error = {
                            "code": "DEADLINE_EXCEEDED",
                            "message": "Deadline exceeded",
                        }
                        break

                    self.balancer.release_instance(iid)
                    self._record_breaker_after_attempt(breaker, iid, state_before, "success")
                    self.logger.log(
                        "result",
                        request=request_num,
                        attempt=attempt_num,
                        instance_id=iid,
                        request_id=req_id,
                        ok=True,
                        code=None,
                        latency_ms=latency_ms,
                    )
                    attempts_log.append({"instance_id": iid, "ok": True})
                    total_latency_ms = (time.perf_counter() - start_request_perf) * 1000.0
                    return {
                        "ok": True,
                        "value": res.result["value"],
                        "instance_id": iid,
                        "attempts": attempt_num,
                        "latency_ms": total_latency_ms,
                        "attempts_log": attempts_log,
                    }

                code = res.error.get("code", "PROTOCOL_ERROR") if res.error else "PROTOCOL_ERROR"
                msg = res.error.get("message", "Error") if res.error else "Error"
                if code == "TIMEOUT" and rem_after_call is not None and rem_after_call <= 0:
                    code = "DEADLINE_EXCEEDED"
                    msg = "Deadline exceeded"

                self.balancer.release_instance(iid)
                if code in BREAKER_FAILURE_CODES:
                    self._record_breaker_after_attempt(breaker, iid, state_before, "failure")
                else:
                    self._record_breaker_after_attempt(breaker, iid, state_before, "neutral")

                self.logger.log(
                    "result",
                    request=request_num,
                    attempt=attempt_num,
                    instance_id=iid,
                    request_id=req_id,
                    ok=False,
                    code=code,
                    latency_ms=latency_ms,
                )
                attempts_log.append({"instance_id": iid, "ok": False, "code": code})
                last_error = {"code": code, "message": msg}

                if code == "DEADLINE_EXCEEDED":
                    break
                if code not in RETRYABLE_CODES or attempt_num >= (1 + self.args.max_retries):
                    break

            except Exception as e:
                latency_ms = round((time.perf_counter() - attempt_start) * 1000.0, 3)
                self.balancer.release_instance(iid)
                rem_after_exc = self._remaining_deadline_ms(start_request_perf)
                code = (
                    "DEADLINE_EXCEEDED"
                    if (rem_after_exc is not None and rem_after_exc <= 0)
                    else "CONNECTION_ERROR"
                )
                msg = "Deadline exceeded" if code == "DEADLINE_EXCEEDED" else str(e)

                if code in BREAKER_FAILURE_CODES:
                    self._record_breaker_after_attempt(breaker, iid, state_before, "failure")
                else:
                    self._record_breaker_after_attempt(breaker, iid, state_before, "neutral")

                self.logger.log(
                    "result",
                    request=request_num,
                    attempt=attempt_num,
                    instance_id=iid,
                    request_id=req_id,
                    ok=False,
                    code=code,
                    latency_ms=latency_ms,
                )
                attempts_log.append({"instance_id": iid, "ok": False, "code": code})
                last_error = {"code": code, "message": msg}

                if code == "DEADLINE_EXCEEDED" or code not in RETRYABLE_CODES or attempt_num >= (1 + self.args.max_retries):
                    break

            delay_ms = self.args.base_delay_ms * (2 ** (attempt_num - 1))
            rem_before_wait = self._remaining_deadline_ms(start_request_perf)
            if rem_before_wait is not None and delay_ms >= rem_before_wait:
                last_error = {"code": "DEADLINE_EXCEEDED", "message": "Deadline exceeded"}
                break

            self.logger.log(
                "backoff",
                request=request_num,
                next_attempt=attempt_num + 1,
                delay_ms=delay_ms,
            )
            time.sleep(delay_ms / 1000.0)

        total_latency_ms = (time.perf_counter() - start_request_perf) * 1000.0
        return {
            "ok": False,
            "error": last_error,
            "attempts": attempt_num,
            "latency_ms": total_latency_ms,
            "attempts_log": attempts_log,
        }

    def stop(self):
        self.running = False
        self._stop_event.set()
        if self.refresh_thread and self.refresh_thread.is_alive():
            self.refresh_thread.join(timeout=1.0)