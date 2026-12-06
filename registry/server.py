import argparse
import signal
import sys
import threading
import time
from registry.manager import RegistryManager
from rpc.frame import VERSION_2
from rpc.message import RPCRequest, RPCResponse
from rpc.server import RPCServer


def _make_response(request: RPCRequest, ok: bool, result=None, error=None) -> RPCResponse:
    return RPCResponse(
        ok=ok,
        result=result if ok else None,
        error=error if not ok else None,
        version=request.version if request.version else VERSION_2,
        request_id=request.request_id,
        deadline_ms=0,
    )


def handle_request(request: RPCRequest, manager: RegistryManager) -> RPCResponse:
    # Registry ignores deadlines and copies request_id via RPCServer/response metadata.
    method = request.method
    params = request.params

    if method == "ping":
        return _make_response(request, True, result={"service": "registry"})

    if method == "registry.register":
        try:
            service = params.get("service")
            iid = params.get("instance_id")
            host = params.get("host")
            port = params.get("port")
            if (
                not isinstance(service, str)
                or not isinstance(iid, str)
                or not isinstance(host, str)
                or isinstance(port, bool)
                or not isinstance(port, int)
            ):
                raise ValueError("INVALID_PARAMS")

            interval = manager.register(service, iid, host, port)
            return _make_response(request, True, result={"heartbeat_interval_ms": interval})
        except ValueError as e:
            if str(e) == "INVALID_PARAMS":
                return _make_response(
                    request,
                    False,
                    error={"code": "INVALID_PARAMS", "message": "Invalid parameters"},
                )
            raise
        except Exception:
            return _make_response(
                request,
                False,
                error={"code": "INTERNAL", "message": "Internal error"},
            )

    if method == "registry.heartbeat":
        try:
            iid = params.get("instance_id")
            if not isinstance(iid, str):
                return _make_response(
                    request,
                    False,
                    error={"code": "INVALID_PARAMS", "message": "Invalid parameters"},
                )

            manager.heartbeat(iid)
            return _make_response(request, True, result={})
        except ValueError:
            return _make_response(
                request,
                False,
                error={"code": "INVALID_PARAMS", "message": "Invalid parameters"},
            )
        except KeyError:
            return _make_response(
                request,
                False,
                error={"code": "UNKNOWN_INSTANCE", "message": "Instance not found"},
            )
        except Exception:
            return _make_response(
                request,
                False,
                error={"code": "INTERNAL", "message": "Internal error"},
            )

    if method == "registry.deregister":
        try:
            iid = params.get("instance_id")
            if not isinstance(iid, str):
                return _make_response(
                    request,
                    False,
                    error={"code": "INVALID_PARAMS", "message": "Invalid parameters"},
                )

            manager.deregister(iid)
            return _make_response(request, True, result={})
        except ValueError:
            return _make_response(
                request,
                False,
                error={"code": "INVALID_PARAMS", "message": "Invalid parameters"},
            )
        except Exception:
            return _make_response(
                request,
                False,
                error={"code": "INTERNAL", "message": "Internal error"},
            )

    if method == "registry.lookup":
        try:
            service = params.get("service")
            if not isinstance(service, str):
                return _make_response(
                    request,
                    False,
                    error={"code": "INVALID_PARAMS", "message": "Invalid parameters"},
                )

            instances = manager.lookup(service)
            return _make_response(request, True, result={"instances": instances})
        except ValueError as e:
            if str(e) == "INVALID_PARAMS":
                return _make_response(
                    request,
                    False,
                    error={"code": "INVALID_PARAMS", "message": "Invalid parameters"},
                )
            raise
        except Exception:
            return _make_response(
                request,
                False,
                error={"code": "INTERNAL", "message": "Internal error"},
            )

    return _make_response(
        request,
        False,
        error={"code": "UNKNOWN_METHOD", "message": "Unknown method"},
    )


def main():
    parser = argparse.ArgumentParser(description="Registry Server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--ttl-ms", type=int, default=6000)

    try:
        args = parser.parse_args()
    except SystemExit:
        sys.exit(2)

    manager = RegistryManager(args.ttl_ms)
    server = RPCServer(args.host, args.port)

    def on_ready():
        sys.stdout.write("READY\n")
        sys.stdout.flush()

    server.ready_callback = on_ready

    def request_handler(req):
        return handle_request(req, manager)

    def signal_handler(sig, frame):
        server.shutdown()
        sys.exit(0)

    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)

    server.start(request_handler)

    try:
        while True:
            time.sleep(1)
    except (KeyboardInterrupt, SystemExit):
        pass


if __name__ == "__main__":
    main()