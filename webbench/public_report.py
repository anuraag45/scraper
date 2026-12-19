"""Replay the public study from sanitized response measurements."""
import argparse
import json
import re
from itertools import combinations
from pathlib import Path
from statistics import median

from .public_study import ANCHORS, DEADLINE, COHORTS, WINDOW, url

NAMES = {"defuddle": "Defuddle", "html": "Direct HTML", "jina": "Jina Reader", "markdown": "Markdown.new"}


def evaluate(record):
    error = record["error"]
    ok = error is None
    if ok:
        ends = record["ends"]
        if (record["status"] != 200 or not re.fullmatch("[0-9a-f]{64}", record["sha256"])
                or len(ends) != 3 or any(v is not None and (
                    type(v) is not int or not 0 < v <= record["text_bytes"]) for v in ends)):
            raise ValueError("invalid response measurements")
    else:
        ends = [None] * 3
    if error != "skipped" and not (0 <= record["ms"] < float("inf")):
        raise ValueError("invalid elapsed time")
    complete = all(v is not None for v in ends)
    return dict(usable=ok, attempted=error != "skipped", full=complete,
                within=complete and record["ms"] <= DEADLINE,
                compact=complete and max(ends) <= WINDOW,
                ms=record.get("ms"), anchors=sum(v is not None for v in ends),
                error=error, status=record["status"])


def summarize(study):
    names = COHORTS.get(study["protocol"])
    if not names or study["anchors"] != {
            str(n): list(labels) for n, labels in ANCHORS.items()}:
        raise ValueError("protocol mismatch")
    matrix = {n: {} for n in ANCHORS}
    for row in study["rows"]:
        n, name = row["pep"], row["provider"]
        if (name not in names or row["source"] != url(n) or name in matrix[n]):
            raise ValueError("unmatched response")
        matrix[n][name] = evaluate(row)
    if any(set(group) != set(names) for group in matrix.values()):
        raise ValueError("incomplete study")
    by_tool = {}
    for name in names:
        data = [r[name] for r in matrix.values()]
        usable = [r["ms"] for r in data if r["usable"]]
        totals = {key: sum(row[key] for row in data)
                  for key in ("attempted", "usable", "anchors", "full", "compact", "within")}
        by_tool[name] = dict(**totals, median_ms=round(median(usable), 2) if usable else None)
    paired = {}
    for a, b in combinations(names, 2):
        if any(by_tool[k]["attempted"] < len(matrix) for k in (a, b)):
            continue
        pairs = [(v[a]["within"], v[b]["within"]) for v in matrix.values()]
        paired[a+" vs "+b] = dict(a_only=pairs.count((True, False)),
                                   b_only=pairs.count((False, True)),
                                   both=pairs.count((True, True)),
                                   neither=pairs.count((False, False)))
    return dict(n=len(matrix), revision=study["revision"], run=study["run"],
                totals=by_tool, paired=paired)


def table(study):
    report = summarize(study)
    names = COHORTS[study["protocol"]]
    n = report["n"]
    output = ["| Retrieval path | Attempts | Usable | Anchors | All three | Within 5 s | First 16 KiB | Median ms |",
              "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for name, data in report["totals"].items():
        if data["attempted"] != n:
            output.append(f"| {NAMES[name]} | {data['attempted']} | {data['usable']} | — | — | — | — | — |")
            continue
        output.append(f"| {NAMES[name]} | {data['attempted']} | {data['usable']} | "
                      f"{data['anchors']}/{3*n} | {data['full']}/{n} | {data['within']}/{n} | "
                      f"{data['compact']}/{n} | {data['median_ms'] or '—'} |")
    output += ["", "Each cell gives anchors found and elapsed milliseconds, or an error.", "",
               "| Source | "+" | ".join(NAMES[k] for k in names)+" |", "|---|---:|---:|---:|"]
    index = {(r["pep"], r["provider"]): r for r in study["rows"]}
    for number in ANCHORS:
        cells = [f"[PEP {number}]({url(number)})"]
        for name in names:
            row = evaluate(index[number, name])
            if row["usable"]:
                cells.append(f"{row['anchors']}/3 · {row['ms']:.0f} ms")
            else:
                cells.append(str(row["status"] or row["error"]))
        output.append("| "+" | ".join(cells)+" |")
    return "\n".join(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("--table", action="store_true")
    args = parser.parse_args()
    result = json.loads(args.path.read_text(encoding="utf-8"))
    print(table(result) if args.table else json.dumps(summarize(result), indent=2))
