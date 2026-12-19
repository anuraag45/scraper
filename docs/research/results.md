# Cost-aware catalog retrieval

## Question and method

See [protocol](protocol.md) for hypotheses and the pilot amendment. Source
revision [4978230](https://github.com/anuraag45/scraper/commit/4978230141748ef42fef513d2f846b5ce16b43e9)
contains the engine. The study script and results were added afterward.
[Findings](../../experiments/findings.json) records checksums, trial curves,
selections, intervals and alert deltas.

720 generated tasks, 240 each in development, calibration and holdout. Within
each split, 60 per suite, each with a distinct query. Structured records
are generated before rendering, with source IDs and exact labels. Snapshots
can be reconstructed by seed and checked against individual SHA-256 hashes.
No human labels or copied public pages. This design is reproducible and narrow.
The zero-width and negated-text cases are intentional stressors.

| Suite | Input and expected answer | Success condition |
|---|---|---|
| page | HTML pages → name | Normalized name and exact supporting page |
| fields | HTML → name, price, stock | All fields including nulls plus support |
| search | Keywords and 5–6 records → two current IDs | Both unique IDs, either order |
| research | 1–3 records → days or null | Two or more agreeing records with no conflict or correct refusal, all records cited |

The scorer records exact match separately from case-folded Unicode NFKC
and whitespace normalization. A correct answer with incomplete or extraneous
citations fails. Ranked diagnostics use reciprocal rank, binary NDCG@2 and
recall@2. Field F1 counts matching key/value pairs. No weighted score can
hide an unsupported answer. Failed jobs never qualify for the leaderboard.

## What drove the result?

Basic (1 unit) reads cards or counts keyword occurrences. Markup (3) adds
tables, unique keyword overlap and a second source. Verify (6) follows a local
next link, inspects templates and checks all available records. Template
inspection is static parsing, not browser execution. The preflight function
reads local snapshot features. Access to this inexpensive representation is
an assumption. The model does not price obtaining the initial snapshot.

The evidence policy maximizes calibration success for the observed layout,
breaking ties by lower cost. It selected Basic 90 times, Markup 50 and Verify
100. Each of the 240 outcomes matched Verify. The **41.7% reduction** is
conditional on assumed prices. Savings disappear if the extra preflight costs
2.5 units per request. At a cap of three units, 166/240 succeed. A product
requiring 90% coverage should reject that cap on this workload.

A separate shallow decision tree per tool uses only suite and observable signal,
trained on development data. It tied the lookup policy. A seven-value penalty
sweep on development failed to yield an acceptable improvement. The 0.01
candidate saved nothing on calibration, so the optimizer retained zero.
At 0.12 the development success loss exceeded the five-point tolerance. No
code was generated or executed by this loop.

The randomized first-listed control solved 159/240. Reordering options did
not change evidence-policy results. This is a deterministic policy property.
No conclusions about brand, position or verbosity bias in actual LLMs follow.

## Uncertainty and errors

226/240 gives a descriptive 95% Wilson interval of 90.45–96.49%. The paired
1,000-resample percentile interval on the success difference is [0, 0]
because all observed pairs tie. This cannot establish future equivalence.
Only six layout slots per suite repeat across splits. Samples are not
independent websites. No significance claim, multiple-testing correction or
population guarantee. The fourteen remaining misses include seven search
distractors saying “no longer current” and seven invisible separators in names
(five page, two fields). Add independent publisher families and verified
negation handling before making buying decisions.

## Drift and throughput

Remove table content only for Verify. Both page and fields fall 33.33 points
on 180 matched cases each. Search and research emit no alerts. Comparing the
control to itself yields none. Alert when the mean paired decrease is at
least five points, n ≥ 30 and the upper bootstrap bound is below zero.
The mechanism detects this injected fault, not a vendor incident.

Four worker threads drained 4,320 local jobs in 0.702 seconds in one measured
trial, about 6,151 jobs/s. This excludes enqueueing, analysis and external I/O.
SQLite and warm in-process fixture caches make extrapolation unsafe.

## Replay

From the repo root, verify the archive hashes and rescore both reports.

```sh
python -c "import gzip,json,hashlib,pathlib as p; d=p.Path('experiments'); h=json.loads((d/'findings.json').read_text())['sha256']; assert all(hashlib.sha256((d/k).read_bytes()).hexdigest()==v for k,v in h.items()); [p.Path(k+'.json').write_bytes(gzip.decompress((d/(k+'.json.gz')).read_bytes())) for k in ('control','fault')]"
python -m webbench replay control.json
python -m webbench replay fault.json
```

Replay validates case hashes, completeness and scores, recalculating policies
when present. The fault archive contains job results only. The hashes detect
file changes relative to the manifest. They do not authenticate the author.
