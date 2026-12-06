import argparse
import json
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from client.manager import ClientManager


def calculate_percentile(data, percentile):
    if not data:
        return None
    sorted_data = sorted(data)
    index = (percentile / 100.0) * len(sorted_data)
    rank = math.ceil(index)
    if rank <= 0:
        return sorted_data[0]
    return sorted_data[min(len(sorted_data) - 1, rank - 1)]


def main():
    parser = argparse.ArgumentParser(description="Stats Client")
    subparsers = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--registry", required=True, help="Address of the registry (HOST:PORT)")
    common.add_argument(
        "--strategy",
        default="round_robin",
        choices=["round_robin", "least_connections"],
        help="Load-balancing strategy",
    )
    common.add_argument("--timeout-ms", type=int, default=2000, help="Attempt timeout")
    common.add_argument("--deadline-ms", type=int, default=5000, help="Whole request deadline")
    common.add_argument("--max-retries", type=int, default=3, help="Max retries")
    common.add_argument("--base-delay-ms", type=int, default=100, help="Backoff base delay")
    common.add_argument("--breaker-threshold", type=int, default=3, help="Circuit breaker threshold")
    common.add_argument("--breaker-reset-ms", type=int, default=5000, help="Circuit breaker reset time")
    common.add_argument("--breaker-successes", type=int, default=2, help="Half-open success threshold")
    common.add_argument("--refresh-ms", type=int, default=1000, help="Registry refresh interval")
    common.add_argument("--events", help="Event log file")

    call_parser = subparsers.add_parser("call", parents=[common])
    call_parser.add_argument("op", help="Operation")
    call_parser.add_argument("values", nargs="+", type=float, help="Values")

    load_parser = subparsers.add_parser("load", parents=[common])
    load_parser.add_argument("op", help="Operation")
    load_parser.add_argument("values", nargs="+", type=float, help="Values")
    load_parser.add_argument("--requests", type=int, default=100, help="Number of requests")
    load_parser.add_argument("--concurrency", type=int, default=1, help="Max concurrent requests")

    try:
        args = parser.parse_args()
    except SystemExit:
        sys.exit(2)

    if args.requests < 0 if hasattr(args, "requests") else False:
        sys.exit(2)
    if hasattr(args, "concurrency") and args.concurrency < 1:
        sys.exit(2)

    try:
        manager = ClientManager(args)
    except Exception as exc:
        print(f"Error initializing client: {exc}", file=sys.stderr)
        sys.exit(2)

    try:
        if args.command == "call":
            req_id = manager._allocate_request_id()
            res = manager.execute_request(args.op, args.values, request_num=1, request_id=req_id)
            if res["ok"]:
                out = {
                    "ok": True,
                    "value": res["value"],
                    "instance_id": res["instance_id"],
                    "attempts": res["attempts"],
                }
            else:
                out = {
                    "ok": False,
                    "error": res["error"],
                    "attempts": res["attempts"],
                }
            print(json.dumps(out))
            sys.exit(0 if res["ok"] else 1)

        elif args.command == "load":
            start_time = time.perf_counter()
            results = []
            req_ids = [manager._allocate_request_id() for _ in range(args.requests)]

            if args.requests > 0:
                with ThreadPoolExecutor(max_workers=args.concurrency) as executor:
                    futures = [
                        executor.submit(
                            manager.execute_request,
                            args.op,
                            args.values,
                            i + 1,
                            req_ids[i],
                        )
                        for i in range(args.requests)
                    ]
                    for f in futures:
                        results.append(f.result())

            duration_ms = (time.perf_counter() - start_time) * 1000.0
            succeeded = [r for r in results if r["ok"]]
            failed = [r for r in results if not r["ok"]]
            latencies = [r["latency_ms"] for r in succeeded]

            errors = {}
            for r in failed:
                code = r["error"]["code"]
                errors[code] = errors.get(code, 0) + 1

            per_instance = {}
            for r in results:
                for attempt in r.get("attempts_log", []):
                    iid = attempt["instance_id"]
                    if iid is None:
                        continue
                    if iid not in per_instance:
                        per_instance[iid] = {"attempts": 0, "succeeded": 0, "failed": 0}

                    per_instance[iid]["attempts"] += 1
                    if attempt["ok"]:
                        per_instance[iid]["succeeded"] += 1
                    else:
                        per_instance[iid]["failed"] += 1

            print(
                json.dumps(
                    {
                        "requests": args.requests,
                        "succeeded": len(succeeded),
                        "failed": len(failed),
                        "errors": errors,
                        "per_instance": per_instance,
                        "latency_ms": {
                            "avg": (sum(latencies) / len(latencies)) if latencies else None,
                            "p50": calculate_percentile(latencies, 50),
                            "p95": calculate_percentile(latencies, 95),
                            "max": max(latencies) if latencies else None,
                        },
                        "duration_ms": duration_ms,
                    },
                    indent=2,
                )
            )
            sys.exit(0)
    finally:
        manager.stop()


if __name__ == "__main__":
    main()