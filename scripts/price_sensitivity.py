"""Reprice recorded decisions without refitting or contacting a provider."""
import gzip
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def reprice(trace, price):
    result = {}
    for name in ("verify", "evidence", "learned", "rules", "capped"):
        rows = [r for r in trace if r["policy"] == name]
        hits = sum(r["success"] for r in rows)
        cost = sum(price if r["tool"] == "verify" else r["units"] for r in rows)
        result[name] = dict(tasks=len(rows), solved=hits, modeled_units=cost,
                            units_per_success=cost / hits if hits else None)
    return result


if __name__ == "__main__":
    source = Path("experiments/control.json.gz")
    trace = json.loads(gzip.decompress(source.read_bytes()))["research"]["trace"]
    prices = {r["tool"]: r["units"] for r in trace}
    now = datetime.now(timezone.utc)
    output = dict(command="python -m scripts.price_sensitivity", date=now.isoformat(),
                  commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                  source=str(source.as_posix()), sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                  baseline=prices, synthetic=True,
                  verify_price={p: reprice(trace, p) for p in sorted({*prices.values(), 2 * prices["verify"]})})
    path = source.with_name(f"prices-{now:%Y%m%dT%H%M%S%fZ}.json")
    with path.open("x", encoding="utf8") as handle:
        print(json.dumps(output, indent=2), file=handle)
    print(path)
