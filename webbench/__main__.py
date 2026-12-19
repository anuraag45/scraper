"""Local command line. All normal runs are offline."""
import argparse
import json
import time
from pathlib import Path

from . import live_lab, store
from .config import Config
from .data import SEED, manifest


def main():
    p = argparse.ArgumentParser(prog="python -m webbench")
    p.add_argument("command", choices=["run", "enqueue", "worker", "status", "report",
                                       "replay", "dataset", "compare", "schedule", "cancel"])
    p.add_argument("ids", nargs="*")
    p.add_argument("--out", type=Path)
    p.add_argument("--seed", type=int, default=SEED)
    p.add_argument("--threads", type=int, choices=range(1, 9), default=4)
    p.add_argument("--interval", type=int, default=86400)
    p.add_argument("--fault", action="store_true")
    args = p.parse_args()
    config = Config(seed=args.seed, fault=args.fault).model_dump()
    cmd = args.command
    store.init()
    if cmd == "worker":
        live_lab.init()
        while True:
            live_lab.work()
            store.drain(args.threads)
            time.sleep(1)
    if cmd == "schedule":
        if args.interval < 60:
            p.error("interval must be >=60 seconds")
        while True:
            token = f"scheduled:{args.seed}:{args.interval}:{args.fault}:{int(time.time())//args.interval}"
            run = store.enqueue(config, token)
            store.drain(args.threads)
            if args.ids and store.status(run)["state"] == "completed":
                store.compare(args.ids[0], run)
            time.sleep(args.interval)
    if cmd == "dataset":
        data = manifest(args.seed)
    elif cmd in ("run", "enqueue"):
        run = store.enqueue(config)
        if cmd == "run":
            store.drain(args.threads)
            data = store.report(run, experiment=True)
        else:
            data = {"id": run}
    elif cmd == "compare" and len(args.ids) == 2:
        data = store.compare(*args.ids)
    elif len(args.ids) == 1 and cmd != "compare":
        data = {"replay": store.replay, "report": lambda i: store.report(i, True),
                "status": store.status, "cancel": store.cancel}[cmd](args.ids[0])
    else:
        p.error("provide run ID(s) or a replay file")
    if args.out:
        args.out.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
        if isinstance(data, dict) and "run" in data:
            print(json.dumps(data["run"]))
    else:
        print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
