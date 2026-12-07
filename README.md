# CS446/CS646 HW2: A Resilient Microservice System

> **Starter repository.** Clone this repository to start HW2 (handout Section 5), and do not push to it.
> Keep your own copy private. The handout is on Canvas, and the specification is [`docs/SPEC.md`](docs/SPEC.md).
> `README.md` is one of your graded files: replace the prompts below with your own content, and delete this note.

## Repository layout

| Path | Owner | Contents |
|---|---|---|
| `docs/` | Course | The specification and related documents. Do not edit; updates arrive with `git pull`. |
| `AGENTS.md` | You | Rules for your coding agent. Create it before you write any code (handout Section 6.3). |
| `rpc/` | You | Shared library used by all three programs: framing, messages, server loop, client stub. |
| `registry/` | You | The registry program. |
| `services/stats/` | You | The stats service program. |
| `client/` | You | Load balancing, retries, circuit breakers, and the command line. |
| `tests/` | You | Your own tests. |
| `deploy/` | You | Scripts and screenshots for your GCP deployment. |
| `chatlogs/` | You | Exported agent sessions. |
| `README.md`, `DESIGN.md`, `DEPLOYMENT.md`, `AI_REVIEW.md` | You | Documentation (handout Section 8.2). |

Course updates, including the protocol version 2 change request on [FILL IN: change request date], arrive with:

```
git pull --no-rebase origin main
```

Commit your work before you pull.

## How to run

Run commands from the repository root with Python 3.10+ (python on Windows or python3 on Linux/GCP).

### On your computer (local)

Start the registry:

python -m registry --host 127.0.0.1 --port 8000 --ttl-ms 6000

Start stats service instances (each in its own terminal):

python -m services.stats --registry 127.0.0.1:8000 --host 127.0.0.1 --port 9000 --advertise-host 127.0.0.1 --advertise-port 9000
python -m services.stats --registry 127.0.0.1:8000 --host 127.0.0.1 --port 9001 --advertise-host 127.0.0.1 --advertise-port 9001

Run the client (call for a single request or load for multiple requests):

python -m client call --registry 127.0.0.1:8000 sum 1 2 3.5
python -m client load --registry 127.0.0.1:8000 --strategy round_robin --requests 100 --concurrency 4 avg 1 2 3 4

On GCP

Start the registry and stats instances on your GCP VMs listening on 0.0.0.0 with --advertise-host set to each VM's reachable address, then run the client from your local machine pointed at --registry <HOST>:<PORT> (see DEPLOYMENT.md for details).

## How to run the tests

Run all tests from the repository root (use python on Windows or python3 on Linux/GCP):

python -m unittest discover tests

## Status

Working: Protocol v2 framing (request_id and deadline_ms), deadline enforcement on stats.compute, backward compatibility for v1 requests on servers, registry registration/heartbeats/expiry/lookup, stats operations (sum, avg, min, max, multiply), client load balancing (round_robin and least_connections), retries with exponential backoff, circuit breakers, call and load commands, event logging, and all 32 tests in tests/.

## Author

Bruna Ruby Andreotti, CS446
