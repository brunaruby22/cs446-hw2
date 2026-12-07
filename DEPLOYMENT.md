# Deployment on GCP

![Registry and stats service running on cs446-vm](deploy/screenshots/FinalScreenshotALL.png)

## Programs running on GCP

Both services ran on VM `cs446-vm` (`us-east1-b`, external IP `34.75.60.8`, internal IP `10.142.0.2`):
* **Registry:** `python3 -m registry --host 0.0.0.0 --port 8000 --ttl-ms 6000`
* **Stats service:** `python3 -m services.stats --registry 127.0.0.1:8000 --host 0.0.0.0 --port 9000 --advertise-host 34.75.60.8 --advertise-port 9000`

## Client output

![Client call and load output](deploy/screenshots/FinalScreenshotALL.png)

Ran from Windows PowerShell against `34.75.60.8:8000`:

```text
PS C:\Users\Bruna\Desktop\Fall26\CS446\hw2> python -c "import socket; s = socket.create_connection(('34.75.60.8', 8000), timeout=3); print('PORT 8000 OK'); s.close()"
PORT 8000 OK
PS C:\Users\Bruna\Desktop\Fall26\CS446\hw2> python -m client call --registry 34.75.60.8:8000 sum 1 2 3.5
{"ok": true, "value": 6.5, "instance_id": "34.75.60.8:9000", "attempts": 1}
PS C:\Users\Bruna\Desktop\Fall26\CS446\hw2> python -m client load --registry 34.75.60.8:8000 --strategy round_robin --requests 20 --concurrency 4 avg 1 2 3 4
{
  "requests": 20,
  "succeeded": 20,
  "failed": 0,
  "errors": {},
  "per_instance": {
    "34.75.60.8:9000": {
      "attempts": 20,
      "succeeded": 20,
      "failed": 0
    }
  },
  "latency_ms": {
    "avg": 108.21622999992542,
    "p50": 107.980699999873405,
    "p95": 118.54719999973895,
    "max": 123.26570000004722
  },
  "duration_ms": 558.675400001448
}

## Notes (optional)

Both the registry and the stats service ran on cs446-vm, while the client ran locally on Windows PowerShell.

External connections from the local client timed out initially until an ingress firewall rule was added on the default VPC network allowing TCP ports 8000 and 9000.

Connecting services.stats to --registry 127.0.0.1:8000 inside the VM while setting --advertise-host 34.75.60.8 --advertise-port 9000 allowed local registration on the VM and external reachability (34.75.60.8:9000) for the client.
