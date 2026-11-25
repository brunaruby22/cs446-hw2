import time
import threading
import json
from typing import List, Dict, Any, Optional
from rpc.client import RPCClient
from rpc.message import RPCRequest
from client.balancer import LoadBalancer
from client.circuit_breaker import BreakerState
from client.events import EventLogger

class ClientManager:
    def __init__(self, args):
        self.args = args
        self.logger = EventLogger(args.events)
        self.logger.clear()
        self.balancer = LoadBalancer(args.strategy)
        self.rpc_client = RPCClient()
        
        self.registry_host, self.registry_port = args.registry.split(":")
        self.registry_port = int(self.registry_port)
        
        # Initial lookup to populate instances before starting refresh loop or handling requests
        self._do_lookup()
        
        self.running = True
        self.refresh_thread = threading.Thread(target=self._refresh_loop, daemon=True)
        self.refresh_thread.start()

    def _refresh_loop(self):
        while self.running:
            self._do_lookup()
            time.sleep(self.args.refresh_ms / 1000.0)

    def _do_lookup(self):
        try:
            # Use RPCClient to call registry.lookup
            res = self.rpc_client.call(
                self.registry_host, 
                self.registry_port, 
                "registry.lookup", 
                {"service": "stats"}
            )
            if res.ok:
                instances = res.result["instances"]
                # Log what we received for debugging if needed
                # print(f"Lookup received: {instances}")
                self.balancer.update_instances(
                    instances, 
                    self.args.breaker_threshold, 
                    self.args.breaker_reset_ms, 
                    self.args.breaker_successes
                )
                ids = [inst[0] for inst in self.balancer.instances]
                self.logger.log("instances", ids=ids)
                self.logger.log("instances", ids=ids)
        except Exception:
            pass

    def execute_request(self, op: str, values: List[float], request_id: int) -> Dict[str, Any]:
        start_request_time = time.perf_counter()
        attempt_count = 0
        last_error = None
        attempts_log = []
        last_error = None
        attempts_log = []
        
        while attempt_count < (1 + self.args.max_retries):
            attempt_count += 1
            
            # 1. Choose instance
            inst_tuple = self.balancer.choose_instance()
            if not inst_tuple:
                # NO_INSTANCES
                self.logger.log("attempt", request=request_id, attempt=attempt_count, instance_id=None)
                last_error = {"code": "NO_INSTANCES", "message": "No eligible instances"}
                self.logger.log("result", request=request_id, attempt=attempt_count, instance_id=None, ok=False, code="NO_INSTANCES", latency_ms=0.0)
                attempts_log.append({"instance_id": None, "ok": False, "code": "NO_INSTANCES"})
                
                if not self._should_retry("NO_INSTANCES"):
                    break
                
                delay = self._get_backoff(attempt_count)
                self.logger.log("backoff", request=request_id, next_attempt=attempt_count + 1, delay_ms=delay)
                time.sleep(delay / 1000.0)
                continue

            iid, host, port, breaker = inst_tuple
            start_time = time.perf_counter()
            self.logger.log("attempt", request=request_id, attempt=attempt_count, instance_id=iid)
            
            try:
                res = self.rpc_client.call(
                    host, 
                    port, 
                    "stats.compute", 
                    {"op": op, "values": values}, 
                    timeout_ms=self.args.timeout_ms
                )
                latency = (time.perf_counter() - start_time) * 1000
                
                if res.ok:
                    # Log breaker transition if any
                    old_state = breaker.state
                    breaker.record_success()
                    if old_state != breaker.state:
                        self.logger.log("breaker", instance_id=iid, from_=old_state.name, to=breaker.state.name)
                    
                    self.logger.log("result", request=request_id, attempt=attempt_count, instance_id=iid, ok=True, code=None, latency_ms=latency)
                    self.balancer.release_instance(iid)
                    attempts_log.append({"instance_id": iid, "ok": True})
                    total_latency = (time.perf_counter() - start_request_time) * 1000
                    return {"ok": True, "value": res.result["value"], "instance_id": iid, "attempts": attempt_count, "latency_ms": total_latency, "attempts_log": attempts_log}
                else:
                    # Server error
                    code = res.error["code"]
                    last_error = {"code": code, "message": res.error["message"]}
                    self._update_breaker(breaker, code, iid)
                    self.logger.log("result", request=request_id, attempt=attempt_count, instance_id=iid, ok=False, code=code, latency_ms=latency)
                    self.balancer.release_instance(iid)
                    attempts_log.append({"instance_id": iid, "ok": False, "code": code})
                    
                    if not self._should_retry(code):
                        break
                        
            except Exception as e:
                latency = (time.perf_counter() - start_time) * 1000
                code = "CONNECTION_ERROR"
                last_error = {"code": code, "message": str(e)}
                self._update_breaker(breaker, code, iid)
                self.logger.log("result", request=request_id, attempt=attempt_count, instance_id=iid, ok=False, code=code, latency_ms=latency)
                self.balancer.release_instance(iid)
                attempts_log.append({"instance_id": iid, "ok": False, "code": code})
                
                if not self._should_retry(code):
                    break

            if attempt_count < (1 + self.args.max_retries):
                delay = self._get_backoff(attempt_count)
                self.logger.log("backoff", request=request_id, next_attempt=attempt_count + 1, delay_ms=delay)
                time.sleep(delay / 1000.0)
        
        total_latency = (time.perf_counter() - start_request_time) * 1000
        return {"ok": False, "error": last_error, "attempts": attempt_count, "latency_ms": total_latency, "attempts_log": attempts_log}

    def _update_breaker(self, breaker, code, instance_id):
        # Failure: TIMEOUT, CONNECTION_ERROR, PROTOCOL_ERROR, INTERNAL
        if code in ["TIMEOUT", "CONNECTION_ERROR", "PROTOCOL_ERROR", "INTERNAL"]:
            old_state = breaker.state
            breaker.record_failure()
            if old_state != breaker.state:
                self.logger.log("breaker", instance_id=instance_id, from_=old_state.name, to=breaker.state.name)

    def _should_retry(self, code):
        # Table 2: INTERNAL, TIMEOUT, CONNECTION_ERROR, PROTOCOL_ERROR, NO_INSTANCES
        return code in ["INTERNAL", "TIMEOUT", "CONNECTION_ERROR", "PROTOCOL_ERROR", "NO_INSTANCES"]

    def _get_backoff(self, attempt_count):
        # base-delay-ms * 2^(a-2) where a is the attempt we are about to make
        # Actually, "Before attempt number a (a=2, 3, ...) it waits..."
        # So if we just finished attempt 1 and are about to do 2: a=2 -> 2^0 = 1
        # If we finished 2 and are about to do 3: a=3 -> 2^1 = 2
        a = attempt_count + 1
        return self.args.base_delay_ms * (2**(a - 2))

    def stop(self):
        self.running = False
