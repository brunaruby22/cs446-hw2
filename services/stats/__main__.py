import argparse
import sys
import signal
import time
from typing import List
from rpc.server import RPCServer
from rpc.message import RPCRequest, RPCResponse
from rpc.frame import RPCError
from services.stats.compute import compute_value
from services.stats.registry_client import RegistryClient

def handle_request(request: RPCRequest, instance_id: str, delay_ms: int) -> RPCResponse:
    if request.method == "ping":
        return RPCResponse(ok=True, result={"service": "stats", "instance_id": instance_id})
    
    if request.method == "stats.compute":
        params = request.params
        op = params.get("op")
        values = params.get("values")
        
        # 1. Validate op
        if not isinstance(op, str) or op not in ["sum", "avg", "min", "max", "multiply"]:
            return RPCResponse(ok=False, error={"code": "INVALID_PARAMS", "message": "Invalid op"})
        
        # 2. Validate values is array of numbers (reject bools)
        if not isinstance(values, list) or not values:
            return RPCResponse(ok=False, error={"code": "INVALID_PARAMS", "message": "values must be non-empty list"})
        
        for v in values:
            # In Python, isinstance(True, int) is True. Must explicitly check.
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                return RPCResponse(ok=False, error={"code": "INVALID_PARAMS", "message": "values must contain only numbers"})

        # Apply simulation delay
        if delay_ms > 0:
            time.sleep(delay_ms / 1000.0)
            
        try:
            val = compute_value(op, [float(v) for v in values])
            return RPCResponse(ok=True, result={"value": val, "instance_id": instance_id})
        except FloatingPointError:
            return RPCResponse(ok=False, error={"code": "RESULT_NOT_FINITE", "message": "Result is infinite or NaN"})
        except ValueError as e:
            return RPCResponse(ok=False, error={"code": "INVALID_PARAMS", "message": str(e)})
        except Exception:
            return RPCResponse(ok=False, error={"code": "INTERNAL", "message": "Internal error"})
            
    return RPCResponse(ok=False, error={"code": "UNKNOWN_METHOD", "message": "Method not found"})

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
        # argparse exits with 2 by default on error, which matches spec
        sys.exit(2)

    # Handle registry address
    try:
        reg_host, reg_port_str = args.registry.split(":")
        reg_port = int(reg_port_str)
    except ValueError:
        print("Error: --registry must be in HOST:PORT format", file=sys.stderr)
        sys.exit(2)

    # Handle advertise-port default
    adv_port = args.advertise_port if args.advertise_port is not None else args.port
    
    # Handle instance_id default
    inst_id = args.instance_id if args.instance_id is not None else f"{args.advertise_host}:{adv_port}"

    # 1. Bind/Listen First (so we know the port if it's 0)
    server = RPCServer(args.host, args.port)
    
    # We need the actual port for the instance_id if we used 0
    # But RPCServer.start binds. Let's modify it slightly or wrap it.
    # Actually, RPCServer uses bind((self.host, self.port)).
    # We can get the actual port from the socket after bind.
    
    def on_ready():
        print("READY")
        sys.stdout.flush()

    server.ready_callback = on_ready
    
    # Wrap the handler to inject state
    def handler(req):
        return handle_request(req, inst_id, args.delay_ms)

    # Start server
    server.start(handler)
    
    # Get actual port if it was 0
    actual_port = server._server_sock.getsockname()[1]
    # Update inst_id if it was default and port was 0
    if args.instance_id is None and args.port == 0:
        inst_id = f"{args.advertise_host}:{actual_port}"

    # 2. Start Registry Client
    reg_client = RegistryClient(reg_host, reg_port, inst_id, args.advertise_host, adv_port)
    reg_client.start()

    def signal_handler(sig, frame):
        reg_client.stop()
        server.shutdown()
        sys.exit(0)

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    # Keep main thread alive
    while True:
        time.sleep(1)

if __name__ == "__main__":
    main()
