"""Recreate the research bundle with python -m scripts.study."""
import gzip
import hashlib
import io
import json
import os
import tempfile
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path
from time import perf_counter

from webbench import store
from webbench.config import Config
from webbench.data import manifest


def write(name, doc):
    raw = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    path = Path("experiments", name)
    path.write_bytes(gzip.compress(raw, mtime=0) if name.endswith(".gz") else raw)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def study():
    store.init()
    control = store.enqueue(Config().model_dump())
    fault = store.enqueue(Config(fault=True).model_dump())
    start = perf_counter()
    with redirect_stdout(io.StringIO()):
        store.drain(4)
    elapsed = perf_counter()-start
    summary = store.report(control, experiment=True)
    assert summary["run"]["state"] == store.status(fault)["state"] == "completed"
    alerts = store.compare(control, fault)
    assert {r["suite"] for r in alerts} == {"fields", "page"}
    assert not store.compare(control, control)
    failures = Counter(r["suite"] for r in summary["rows"] if r["tool"] == "verify"
                       and r["id"].startswith("holdout-") and not r["metrics"]["success"])
    hashes = {"control.json.gz": write("control.json.gz", summary),
              "fault.json.gz": write("fault.json.gz", store.report(fault)),
              "manifest.json": write("manifest.json", manifest())}
    metrics = {k: v for k, v in summary["research"].items() if k != "trace"}
    findings = dict(sha256=hashes, alerts=alerts, failures=failures,
                    metadata=summary["run"]["metadata"], research=metrics,
                    queue=dict(threads=4, jobs=4320, seconds=elapsed, jobs_per_second=4320/elapsed))
    Path("experiments/findings.json").write_text(json.dumps(findings, indent=2)+"\n")
    print(findings["queue"], alerts, failures)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        os.environ["WEBBENCH_DB"] = str(Path(temp, "study.db"))
        study()
