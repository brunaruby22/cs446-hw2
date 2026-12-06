import argparse
import math
import signal
import sys
import threading
import time
from typing import List
from rpc.frame import VERSION_2
from rpc.message import RPCRequest, RPCResponse
from rpc.server import RPCServer
from services.stats.compute import compute_value
from services.stats.registry_client import RegistryClient


def _reply(request: RPCRequest, ok: bool, result=None, error=None) -> RPCResponse:
    return RPCResponse(
        ok=ok,
        result=result if ok else None,
        error=error if not ok else None,
        version=request.version if request.version else VERSION_2,
        request_id=request.request_id,
        deadline_ms=0,
    )


def handle_request(
    request: RPCRequest,
    instance_id: str,
    delay_ms: int,
    arrived_monotonic: float | None = None,
) -> RPCResponse:
    if arrived_monotonic is None:
        arrived_monotonic = time.monotonic()

    if request.method == "ping":
        return _reply(request, True, result={"service": "stats", "instance_id": instance_id})

    if request.method == "stats.compute":
        params = request.params
        op = params.get("op")
        values = params.get("values")

        if not isinstance(op, str) or op not in ["sum", "avg", "min", "max", "multiply"]:
            return _reply(
                request,
                False,
                error={"code": "INVALID_PARAMS", "message": "Invalid op"},
            )

        if not isinstance(values, list) or not values:
            return _reply(
                request,
                False,
                error={"code": "INVALID_PARAMS", "message": "values must be non-empty list"},
            )

        float_values: List[float] = []
        for v in values:
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                return _reply(
                    request,
                    False,
                    error={"code": "INVALID_PARAMS", "message": "values must contain only numbers"},
                )
            try:
                fv = float(v)
            except OverflowError:
                return _reply(
                    request,
                    False,
                    error={"code": "INVALID_PARAMS", "message": "Number out of range"},
                )
            if not math.isfinite(fv):
                return _reply(
                    request,
                    False,
                    error={"code": "INVALID_PARAMS", "message": "Number must be finite"},
                )
            float_values.append(fv)

        deadline_ms = request.deadline_ms or 0
        if deadline_ms > 0:
            elapsed_ms = (time.monotonic() - arrived_monotonic) * 1000.0
            remaining_ms = deadline_ms - elapsed_ms
            if remaining_ms <= 0 or (delay_ms > 0 and delay_ms >= remaining_ms):
                return _reply(
                    request,
                    False,
                    error={"code": "DEADLINE_EXCEEDED", "message": "Deadline exceeded"},
                )

        if delay_ms > 0:
            if deadline_ms > 0:
                elapsed_ms = (time.monotonic() - arrived_monotonic) * 1000.0
                remaining_sec = max(0.0, (deadline_ms - elapsed_ms) / 1000.0)
                sleep_sec = min(delay_ms / 1000.0, remaining_sec)
                if sleep_sec > 0:
                    time.sleep(sleep_sec)
                if (time.monotonic() - arrived_monotonic) * 1000.0 > deadline_ms:
                    return _reply(
                        request,
                        False,
                        error={"code": "DEADLINE_EXCEEDED", "message": "Deadline exceeded"},
                    )
            else:
                time.sleep(delay_ms / 1000.0)

        try:
            val = compute_value(op, float_values)
            if deadline_ms > 0 and (time.monotonic() - arrived_monotonic) * 1000.0 > deadline_ms:
                return _reply(
                    request,
                    False,
                    error={"code": "DEADLINE_EXCEEDED", "message": "Deadline exceeded"},
                )
            return _reply(request, True, result={"value": val, "instance_id": instance_id})
        except FloatingPointError:
            return _reply(
                request,
                False,
                error={"code": "RESULT_NOT_FINITE", "message": "Result is infinite or NaN"},
            )
        except ValueError as e:
            return _reply(
                request,
                False,
                error={"code": "INVALID_PARAMS", "message": str(e)},
            )
        except Exception:
            return _reply(
                request,
                False,
                error={"code": "INTERNAL", "message": "Internal error"},
            )

    return _reply(
        request,
        False,
        error={"code": "UNKNOWN_METHOD", "message": "Method not found"},
    )


def main():
    parser = argparse.ArgumentParser(description="Stats Service Instance")
    parser.add_argument("--registry", required=True, help="Registry address HOST:PORT")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=9000)
    parser.add_argument("--advertise-host", default="127.0.0.1")
    parser.add_argument("--advertise-port", type=int)
    parser.add_argument("--id", dest="instance_id")
    parser.add_argument("--delay-ms", type=int, default=0)

    try:
        args = parser.parse_args()
    except SystemExit:
        sys.exit(2)

    if ":" not in args.registry:
        print("Error: --registry must be in HOST:PORT format", file=sys.stderr)
        sys.exit(2)

    reg_host, reg_port_str = args.registry.rsplit(":", 1)
    try:
        reg_port = int(reg_port_str)
    except ValueError:
        print("Error: --registry port must be an integer", file=sys.stderr)
        sys.exit(2)

    if not reg_host or not (1 <= reg_port <= 65535) or args.delay_ms < 0:
        print("Error: invalid arguments", file=sys.stderr)
        sys.exit(2)

    adv_port = args.advertise_port if args.advertise_port is not None else args.port
    inst_id = (
        args.instance_id
        if args.instance_id is not None
        else f"{args.advertise_host}:{adv_port}"
    )

    server = RPCServer(args.host, args.port)
    stop_event = threading.Event()
    state_lock = threading.Lock()
    current_inst_id = inst_id

    def on_ready():
        sys.stdout.write("READY\n")
        sys.stdout.flush()

    server.ready_callback = on_ready

    def handler(req):
        arrived = time.monotonic()
        with state_lock:
            active_id = current_inst_id
        return handle_request(req, active_id, args.delay_ms, arrived_monotonic=arrived)

    server.start(handler)

    actual_port = server._server_sock.getsockname()[1] if server._server_sock else args.port
    if args.advertise_port is None and args.port == 0:
        adv_port = actual_port
    with state_lock:
        if args.instance_id is None:
            current_inst_id = f"{args.advertise_host}:{adv_port}"
        inst_id = current_inst_id

    reg_client = RegistryClient(reg_host, reg_port, inst_id, args.advertise_host, adv_port)
    reg_client.start()

    def signal_handler(sig, frame):
        stop_event.set()

    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)

    try:
        while not stop_event.is_set():
            stop_event.wait(timeout=0.5)
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        reg_client.stop()
        server.shutdown()
        sys.exit(0)


if __name__ == "__main__":
    main()