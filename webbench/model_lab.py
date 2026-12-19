"""Optional paired model experiments. The local benchmark never imports this module."""
import argparse
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean

from .data import UNITS, dataset
from .judge import Chat, panel, selection
from .retrieval import retrieve, score
from .data import task
from .vendors import Gateway


def run(models, count):
    cases = list(dataset().values())
    rates = defaultdict(list)
    samples = []
    for row in cases:
        if row["split"] != "calibration":
            continue
        for tool in UNITS:
            output = retrieve(tool, task(row))
            label = score(row, output)["success"]
            rates[row["signal"], tool].append(label)
            if row["suite"] == "research" and tool != "markup":
                samples.append((row, output, bool(label)))
    # Grade paired correct/incorrect candidates. No identities in judge inputs.
    pairs = [s for s in samples if s[2]][:count] + [s for s in samples if not s[2]][:count]
    grades = panel(models, pairs)
    actions = []
    for i in range(count):
        for suite in ("research", "search", "fields", "page"):
            row = dataset()[f"holdout-{suite}-{i:02}"]
            scores = {t: mean(rates[row["signal"], t]) for t in UNITS}
            conditions = [
                ("no_scores", {}, True, 6, i), ("evidence", scores, True, 6, i),
                ("named", scores, False, 6, i), ("reordered", scores, True, 6, i+31),
                ("budget", scores, True, 3, i),
                ("corrupt", {k: 1-v for k, v in scores.items()}, True, 6, i),
            ]
            for model in models:
                for condition, evidence, blind, cap, seed in conditions:
                    try:
                        action = selection(model, row, evidence, seed, blind, cap)
                        tool = action["tool"]
                        result = score(row, retrieve(tool, task(row)))["success"] if tool else 0
                        action.update(success=result, units=UNITS.get(tool))
                    except (RuntimeError, ValueError):
                        action = dict(model=model.name, error="unavailable_or_invalid")
                    actions.append(dict(id=row["id"], condition=condition, **action))
    return dict(grading=grades, actions=actions)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("models", nargs="+")
    parser.add_argument("--count", type=int, choices=range(1, 11), default=1)
    parser.add_argument("--attempts", type=int, required=True, choices=range(1, 501))
    args = parser.parse_args()
    gateway = Gateway(attempts=args.attempts)
    result = run([Chat(name, gateway) for name in args.models], args.count)
    Path(".local").mkdir(exist_ok=True)
    Path(".local/model-report.json").write_text(json.dumps(result, indent=2))
