"""Matched comparisons and routing policies for a single offline run."""
import random
from collections import Counter, defaultdict
from math import sqrt
from statistics import mean

from .data import UNITS


def interval(k, n):
    """Wilson 95% interval, descriptive under repeated templates."""
    z = 1.96
    mid = (k + z*z / 2) / (n + z*z)
    half = z * sqrt(k*(n-k)/n + z*z/4) / (n + z*z)
    return [round(max(0, mid-half), 4), round(min(1, mid+half), 4)]


def paired(diffs):
    rng = random.Random(712)
    values = sorted(mean(rng.choices(diffs, k=len(diffs))) for _ in range(1000))
    return [round(values[i], 4) for i in (24, 974)]


def summarize(rows):
    groups = defaultdict(list)
    for r in rows:
        groups[r["suite"], r["tool"]].append(r)
    result = []
    for (suite, tool), batch in sorted(groups.items()):
        n = len(batch)
        k = sum(r["metrics"]["success"] for r in batch)
        latencies = sorted(r["ms"] for r in batch)
        result.append(dict(suite=suite, tool=tool, n=n, success=k/n, ci=interval(k, n),
                           p50_ms=latencies[(n-1)//2], p95_ms=latencies[(95*n-1)//100],
                           units=UNITS[tool], units_per_success=n*UNITS[tool]/k if k else None,
                           usd=None, metrics={key: mean(r["metrics"][key] for r in batch)
                                              for key in batch[0]["metrics"]}))
    return result


def drift(before, after, threshold=.05):
    index = {(r["id"], r["tool"]): r for r in before}
    if set(index) != {(r["id"], r["tool"]) for r in after} or len(after) != len(index):
        raise ValueError("unmatched cases")
    groups = defaultdict(list)
    for row in after:
        old = index[row["id"], row["tool"]]
        if old["case_hash"] != row["case_hash"]:
            raise ValueError("dataset changed")
        groups[row["suite"], row["tool"]].append(
            row["metrics"]["success"] - old["metrics"]["success"])
    alerts = []
    for (suite, tool), delta in sorted(groups.items()):
        if len(delta) >= 30 and mean(delta) <= -threshold:
            ci = paired(delta)
            if ci[1] < 0:
                alerts.append(dict(tool=tool, suite=suite, delta=mean(delta), ci=ci,
                                   n=len(delta), severity="high" if mean(delta) <= -.15 else "watch"))
    return alerts


def research(rows):
    from sklearn.feature_extraction import DictVectorizer
    from sklearn.tree import DecisionTreeClassifier

    examples = {}
    for r in sorted(rows, key=lambda r: r["id"]):
        examples.setdefault(r["id"], {})[r["tool"]] = r["metrics"]["success"]
    if not examples or any(set(x) != set(UNITS) for x in examples.values()):
        return {}
    features = {r["id"]: {"suite": r["suite"], "signal": r["signal"]} for r in rows}
    dev, cal, test = ([i for i in examples if i.startswith(s + "-")]
                      for s in ("dev", "calibration", "holdout"))
    if not all((dev, cal, test)):
        return {}
    vector = DictVectorizer(sparse=False)
    matrix = vector.fit_transform([features[i] for i in dev])
    models = {}
    for tool in UNITS:
        model = DecisionTreeClassifier(max_depth=5, min_samples_leaf=6, random_state=19)
        models[tool] = model.fit(matrix, [examples[i][tool] for i in dev])

    def estimates(ids):
        buckets = defaultdict(list)
        for i in ids:
            for t in UNITS:
                buckets[features[i]["signal"], t].append(examples[i][t])
        return {k: mean(v) for k, v in buckets.items()}

    rates = estimates(dev)

    def pick(i, penalty, table=rates, order=tuple(UNITS), cap=6):
        allowed = [t for t in order if UNITS[t] <= cap]
        return max(allowed, key=lambda t: (table[features[i]["signal"], t] - penalty*UNITS[t],
                                           -UNITS[t]))

    def evaluate(ids, choices):
        hits = [examples[i][t] for i, t in zip(ids, choices)]
        cost = sum(UNITS[t] for t in choices)
        return dict(n=len(ids), success=mean(hits), ci=interval(sum(hits), len(ids)),
                    units=cost, units_per_success=cost/sum(hits) if sum(hits) else None,
                    selections=dict(Counter(choices)))

    def trial(ids, penalty):
        return evaluate(ids, [pick(i, penalty) for i in ids])

    # Only fixed numeric candidates. Calibration can veto but never retune.
    grid = [0, .01, .03, .05, .08, .12, .2]
    trials = [dict(penalty=p, **trial(dev, p)) for p in grid]
    candidate = min((r for r in trials[1:] if r["success"] >= trials[0]["success"]-.05),
                    key=lambda r: (r["units"], -r["success"]), default=trials[0])
    penalty = candidate["penalty"]
    base, proposed = trial(cal, 0), trial(cal, penalty)
    accepted = proposed["success"] >= base["success"]-.05 and proposed["units"] < base["units"]
    selected = penalty if accepted else 0
    calibration = estimates(cal)
    rng = random.Random(101)
    order = [rng.sample(list(UNITS), 3) for i in test]
    xtest = vector.transform([features[i] for i in test])
    predictions = {t: dict(zip(test, model.predict_proba(xtest)[:, -1].tolist()))
                   for t, model in models.items()}
    for t, model in models.items():
        if list(model.classes_) == [0]:
            predictions[t] = dict.fromkeys(test, 0)
    choices = {t: [t]*len(test) for t in UNITS}
    choices.update(
        random=[rng.choice(list(UNITS)) for i in test],
        first=[o[0] for o in order],
        rules=["verify" if features[i]["signal"] in ("paged", "template", "cross-check")
               else "markup" for i in test],
        evidence=[pick(i, 0, calibration) for i in test],
        reordered=[pick(i, 0, calibration, o) for i, o in zip(test, order)],
        capped=[pick(i, 0, calibration, cap=3) for i in test],
        learned=[max(UNITS, key=lambda t: (predictions[t][i], -UNITS[t])) for i in test],
        optimized=[pick(i, selected) for i in test],
    )
    outcomes = {}
    trace = []
    for name, tools in choices.items():
        diffs = [examples[i][t]-examples[i]["verify"] for i, t in zip(test, tools)]
        outcomes[name] = dict(**evaluate(test, tools), delta=mean(diffs), paired_ci=paired(diffs))
        for i, t in zip(test, tools):
            trace.append(dict(id=i, policy=name, tool=t, units=UNITS[t], success=examples[i][t],
                              regret=max(examples[i].values())-examples[i][t]))
    return dict(policies=outcomes, trials=trials, calibration=[base, proposed],
                accepted=accepted, candidate=penalty, penalty=selected, trace=trace)
