"""
Load test for the model service: POST /predict with real DICOMs at rising concurrency.

Prints the results table (concurrent users, p50/p95 latency, error rate, throughput,
meets SLO) and saves it to docs/loadtest/. Standard library only.

Usage:
  # Local container (docker compose up -d)
  python3 tools/loadtest.py --url http://localhost:8090

  # Deployed Cloud Run model (uses your gcloud login for the identity token)
  python3 tools/loadtest.py --url https://triage-model-1055320985255.us-central1.run.app --gcloud-auth

  # Custom levels / duration / SLO
  python3 tools/loadtest.py --url ... --levels 1 5 10 20 --seconds 20 --slo-p95-ms 2000 --slo-error-rate 0.01
"""

import argparse
import statistics
import subprocess
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = sorted(p for p in (ROOT / "samples").glob("*.dcm") if not p.name.startswith("bad_"))


def percentile(values, pct):
    if not values:
        return float("nan")
    values = sorted(values)
    k = (len(values) - 1) * pct / 100
    lo, hi = int(k), min(int(k) + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (k - lo)


def one_request(url, body, token, timeout):
    req = urllib.request.Request(f"{url}/predict", data=body, method="POST",
                                 headers={"Content-Type": "application/dicom"})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read()
            ok = resp.status == 200
            status = resp.status
    except urllib.error.HTTPError as exc:
        ok, status = False, exc.code
    except Exception:
        ok, status = False, "conn"
    return ok, (time.perf_counter() - start) * 1000, status


def run_level(url, users, seconds, token, timeout, bodies):
    deadline = time.perf_counter() + seconds
    results, lock = [], threading.Lock()

    def worker(i):
        n = i
        while time.perf_counter() < deadline:
            r = one_request(url, bodies[n % len(bodies)], token, timeout)
            n += users
            with lock:
                results.append(r)

    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=users) as pool:
        list(pool.map(worker, range(users)))
    elapsed = time.perf_counter() - start

    latencies = [ms for ok, ms, _ in results if ok]
    errors = [s for ok, _, s in results if not ok]
    return {
        "users": users,
        "requests": len(results),
        "p50": percentile(latencies, 50),
        "p95": percentile(latencies, 95),
        "error_rate": len(errors) / len(results) if results else 1.0,
        "throughput": len(latencies) / elapsed,
        "error_codes": sorted({str(s) for s in errors}),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--gcloud-auth", action="store_true", help="send a gcloud identity token (Cloud Run)")
    ap.add_argument("--levels", type=int, nargs="+", default=[1, 5, 10, 20])
    ap.add_argument("--seconds", type=int, default=20, help="duration of each level")
    ap.add_argument("--timeout", type=int, default=60)
    ap.add_argument("--slo-p95-ms", type=float, default=2000)
    ap.add_argument("--slo-error-rate", type=float, default=0.01)
    args = ap.parse_args()
    url = args.url.rstrip("/")

    token = None
    if args.gcloud_auth:
        token = subprocess.run(["gcloud", "auth", "print-identity-token"],
                               capture_output=True, text=True, check=True).stdout.strip()

    bodies = [p.read_bytes() for p in SAMPLES]
    print(f"Target {url}/predict · {len(bodies)} sample DICOMs · {args.seconds}s per level")

    ok, ms, status = one_request(url, bodies[0], token, 120)
    print(f"Warm-up request: {'OK' if ok else status} in {ms:.0f} ms (includes any cold start)\n")

    rows = []
    for users in args.levels:
        r = run_level(url, users, args.seconds, token, args.timeout, bodies)
        r["meets"] = r["p95"] <= args.slo_p95_ms and r["error_rate"] <= args.slo_error_rate
        rows.append(r)
        print(f"  {users:>3} users: {r['requests']} requests, p95 {r['p95']:.0f} ms, "
              f"errors {r['error_rate']:.1%}, {r['throughput']:.1f} req/s")

    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    table = [
        f"Load test · {stamp} · {url}/predict · {args.seconds}s per level",
        f"SLO: p95 latency <= {args.slo_p95_ms:.0f} ms and error rate <= {args.slo_error_rate:.0%}",
        "",
        "| Concurrent users | Requests | p50 latency | p95 latency | Error rate | Throughput (req/s) | Meets SLO? |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        err = f"{r['error_rate']:.1%}" + (f" ({', '.join(r['error_codes'])})" if r["error_codes"] else "")
        table.append(f"| {r['users']} | {r['requests']} | {r['p50']:.0f} ms | {r['p95']:.0f} ms | {err} | "
                     f"{r['throughput']:.1f} | {'yes' if r['meets'] else 'no'} |")
    text = "\n".join(table)
    print("\n" + text)

    out_dir = ROOT / "docs" / "loadtest"
    out_dir.mkdir(parents=True, exist_ok=True)
    name = "local" if "localhost" in url else "cloudrun"
    out = out_dir / f"{datetime.now():%Y-%m-%d_%H%M}_{name}.md"
    out.write_text(text + "\n")
    print(f"\nSaved to {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
