# When median latency picks the wrong retrieval tool

**Use direct HTML for this static documentation workload.** It preserved the
same 36 facts as both hosted services in trial two and finished first on every
document. If Markdown output is required, test deadline success directly.
Defuddle's lower median masked four misses at a one-second budget.
Markdown.new met that budget on all twelve in the second trial but only
three in the first. Do not infer a service-level guarantee from either run.

## What was measured

On 19 December 2026 two separate GitHub-hosted jobs fetched twelve public
Python packaging proposals. The [predeclared protocol](public-protocol.md)
requires the creation date and two technical terms within five seconds.
The [source list and scoring targets](../../webbench/public_study.py)
were fixed before collection. Targets were inspected on the source pages
and checked again against direct HTML. We counted presence, not whether
an LLM could correctly interpret a statement. One attempt per path per page.
All elapsed times are client-side from the runner.

## Second trial · matched comparison

[Live run](https://github.com/anuraag45/scraper/actions/runs/50459076993) ·
[Measurements](../../experiments/pep-second.json)

| Retrieval path | Attempts | Usable | Anchors | All three | Within 5 s | First 16 KiB | Median ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| Direct HTML | 12 | 12 | 36/36 | 12/12 | 12/12 | 12/12 | 32.88 |
| Defuddle | 12 | 12 | 36/36 | 12/12 | 12/12 | 12/12 | 551.74 |
| Markdown.new | 12 | 12 | 36/36 | 12/12 | 12/12 | 12/12 | 607.23 |

Each cell gives anchors found and elapsed milliseconds, or an error.

| Source | Direct HTML | Defuddle | Markdown.new |
|---|---:|---:|---:|
| [PEP 440](https://peps.python.org/pep-0440/) | 3/3 · 19 ms | 3/3 · 2052 ms | 3/3 · 781 ms |
| [PEP 508](https://peps.python.org/pep-0508/) | 3/3 · 59 ms | 3/3 · 1047 ms | 3/3 · 635 ms |
| [PEP 517](https://peps.python.org/pep-0517/) | 3/3 · 34 ms | 3/3 · 593 ms | 3/3 · 577 ms |
| [PEP 518](https://peps.python.org/pep-0518/) | 3/3 · 35 ms | 3/3 · 339 ms | 3/3 · 589 ms |
| [PEP 621](https://peps.python.org/pep-0621/) | 3/3 · 30 ms | 3/3 · 413 ms | 3/3 · 556 ms |
| [PEP 660](https://peps.python.org/pep-0660/) | 3/3 · 31 ms | 3/3 · 234 ms | 3/3 · 575 ms |
| [PEP 668](https://peps.python.org/pep-0668/) | 3/3 · 47 ms | 3/3 · 513 ms | 3/3 · 613 ms |
| [PEP 685](https://peps.python.org/pep-0685/) | 3/3 · 29 ms | 3/3 · 320 ms | 3/3 · 581 ms |
| [PEP 723](https://peps.python.org/pep-0723/) | 3/3 · 32 ms | 3/3 · 591 ms | 3/3 · 613 ms |
| [PEP 735](https://peps.python.org/pep-0735/) | 3/3 · 142 ms | 3/3 · 1651 ms | 3/3 · 601 ms |
| [PEP 740](https://peps.python.org/pep-0740/) | 3/3 · 29 ms | 3/3 · 463 ms | 3/3 · 624 ms |
| [PEP 751](https://peps.python.org/pep-0751/) | 3/3 · 34 ms | 3/3 · 1030 ms | 3/3 · 629 ms |

All three pairs tied on all twelve documents at the primary threshold.
The first 16 KiB of each compact output contained all three targets. This is
a ceiling effect. It offers no evidence of better general extraction quality.

**Exploratory sensitivity check.** At one second, direct HTML and Markdown.new
succeeded 12 times each. Defuddle succeeded eight times and exceeded the
deadline on PEPs 440, 508, 735 and 751. The four discordant documents all
favored Markdown.new. The one-second threshold was selected after measurement.
It is useful for designing a follow-up, not a confirmatory test.

## First trial · access failure retained

[Live run](https://github.com/anuraag45/scraper/actions/runs/50458768075) ·
[Measurements](../../experiments/pep-first.json)

Jina Reader returned HTTP 401. The remaining eleven calls were skipped.
Exclude it from quality and speed comparisons. The response does not establish
a general access policy. See the [protocol amendment](public-protocol.md)
for the decision to add Defuddle in a separate trial.

| Retrieval path | Attempts | Usable | Anchors | All three | Within 5 s | First 16 KiB | Median ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| Direct HTML | 12 | 12 | 36/36 | 12/12 | 12/12 | 12/12 | 119.15 |
| Jina Reader | 1 | 0 | — | — | — | — | — |
| Markdown.new | 12 | 12 | 36/36 | 12/12 | 12/12 | 12/12 | 1043.55 |

Each cell gives anchors found and elapsed milliseconds, or an error.

| Source | Direct HTML | Jina Reader | Markdown.new |
|---|---:|---:|---:|
| [PEP 440](https://peps.python.org/pep-0440/) | 3/3 · 115 ms | 401 | 3/3 · 1195 ms |
| [PEP 508](https://peps.python.org/pep-0508/) | 3/3 · 117 ms | skipped | 3/3 · 1186 ms |
| [PEP 517](https://peps.python.org/pep-0517/) | 3/3 · 112 ms | skipped | 3/3 · 1039 ms |
| [PEP 518](https://peps.python.org/pep-0518/) | 3/3 · 181 ms | skipped | 3/3 · 973 ms |
| [PEP 621](https://peps.python.org/pep-0621/) | 3/3 · 121 ms | skipped | 3/3 · 1038 ms |
| [PEP 660](https://peps.python.org/pep-0660/) | 3/3 · 131 ms | skipped | 3/3 · 984 ms |
| [PEP 668](https://peps.python.org/pep-0668/) | 3/3 · 155 ms | skipped | 3/3 · 1048 ms |
| [PEP 685](https://peps.python.org/pep-0685/) | 3/3 · 41 ms | skipped | 3/3 · 1600 ms |
| [PEP 723](https://peps.python.org/pep-0723/) | 3/3 · 121 ms | skipped | 3/3 · 1017 ms |
| [PEP 735](https://peps.python.org/pep-0735/) | 3/3 · 35 ms | skipped | 3/3 · 1206 ms |
| [PEP 740](https://peps.python.org/pep-0740/) | 3/3 · 112 ms | skipped | 3/3 · 949 ms |
| [PEP 751](https://peps.python.org/pep-0751/) | 3/3 · 123 ms | skipped | 3/3 · 1126 ms |

## Limitations and next decision

One publisher, common template, twelve nonrandom documents and no independent
repeats of the full three-way comparison. Independent sampling assumptions
would be weak, so report paired counts and observed times without inferential
claims. Runner location, caches, connection reuse and load are uncontrolled.
The direct baseline produces plain text. It does not preserve Markdown
structure. Test tables, code-block fidelity, independent domains and cold
versus warm requests before adopting a general router. No billing estimates.

## Replay

Recalculate the metrics locally with no credentials or network access.

```sh
python -m webbench.public_report experiments/pep-first.json --table
python -m webbench.public_report experiments/pep-second.json --table
python scripts/public_export.py
```

Open .local/WebBench_Live_Study.html and vary both budgets. The time-only
column reproduces the primary metric at 5,000 ms. Replay verifies record
coverage and recalculates scores from recorded offsets. Response bodies were
discarded, so rescanning the original bytes requires new retrievals. A new
opt-in sample can be collected with python -m webbench.public_study --live
after checking terms and quotas. It writes .local/public-study.json and does
not overwrite the published measurements.

The downloaded workflow archives were checked against GitHub SHA-256 metadata.
The two extracted JSON files have the following SHA-256 values.

- First trial `5e7ee8f318863024ef1ff0b5b7229c47748de0e974a063ad4d56105418eec53c`
- Second trial `fe63ecb333fb87dc6a18b64831f847c2b324a17d27815821c8b671c315153c2e`
