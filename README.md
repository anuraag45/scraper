# WebBench

## Live study · Which retrieval path meets the deadline?

[Results and per-document evidence](docs/research/public-results.md) ·
[Protocol](docs/research/public-protocol.md) ·
[GitHub Actions run](https://github.com/anuraag45/scraper/actions/runs/50459076993)

Direct HTML, Defuddle and Markdown.new each recovered all 36 target facts
across twelve Python packaging proposals within five seconds per page.
In an exploratory one-second check, the hosted service with the faster median
missed four deadlines. The other missed none in that trial. Results varied
between runs. Use direct parsing on these pages and test deadlines before
choosing a hosted service for a broader workload.

Run `python scripts/public_export.py` and open **.local/WebBench_Live_Study.html**
to change the time and text budgets without making vendor requests.

## Synthetic study · Routing by task

**When should a catalog agent spend more to retrieve a better answer?**

On 240 held-out synthetic tasks, routing by calibration evidence solved **226**
using **840 modeled units**. Always using the most capable parser solved the
same 226 using 1,440 units. A learned router tied the simpler policy. Shifting
everything to cheaper tools cost 60 correct answers.

| Held-out policy | Success | Units | Units per success |
|---|---:|---:|---:|
| Evidence by layout | 94.2% | 840 | 3.72 |
| Decision trees | 94.2% | 840 | 3.72 |
| Handwritten rules | 94.2% | 1,020 | 4.51 |
| Always Verify | 94.2% | 1,440 | 6.37 |
| Evidence capped at 3 per task | 69.2% | 460 | 2.77 |

**Decision:** start with the lookup table and reserve extra work for pagination,
templates and multi-source checks. Track coverage alongside cost per success.
The cheapest ratio here hides many failures. These are local algorithms and
hypothetical unit prices. No measured vendor savings or claims about LLM preferences.

[Study and failure analysis](docs/research/results.md) · [Machine-readable findings](experiments/findings.json) · [Protocol](docs/research/protocol.md) · [Engineering map](docs/job-relevance.md)

![Routing report from a completed Chromium CI run](docs/dashboard.png)

## Run locally

Python 3.12. Activate a virtual environment first. No API keys required.

```sh
python -m pip install -r requirements.txt
python -m unittest discover -v
python -m webbench run --out report.json
python -m webbench replay report.json
python -m uvicorn webbench.api:app
```

Open [the dashboard](http://127.0.0.1:8000) and [OpenAPI](http://127.0.0.1:8000/docs).
Select Evidence to inspect a failed case, including the original pages, references
and field scores. The run command executes jobs directly. For asynchronous work,
start `python -m webbench worker` in a second terminal and use
`python -m webbench enqueue` or the authenticated API.

Regenerate both runs with `python -m scripts.study` in a clean checkout. It
overwrites the four files in experiments matching the two reports, manifest and
findings. Run IDs, clocks, revision and timings change. See
[the research notes](docs/research/results.md) for replay without regeneration.

## How it works

```mermaid
flowchart TD
  A[Seeded records] --> B[Pages and evidence]
  C[CLI or FastAPI] --> D[SQLite job leases]
  D --> E[Offline workers]
  B --> E
  E --> F[Predictions and scores]
  F --> G[Routing experiments]
  F --> H[Matched drift alerts]
  G --> I[Dashboard and JSON]
  H --> I
```

A single-host evaluation service with an independent worker process. A separate
opt-in gateway supports five vendor probes and a structured model experiment.
There is no path from dashboard input to a live vendor call.
See [operations](docs/operations.md), [provider contracts](docs/providers.md),
[security](SECURITY.md) and [legacy audit](docs/legacy-audit.md).

## Scope

Independent portfolio research. AI assistance from ChatGPT/Codex was used for
design, implementation, testing and documentation. The original repository
provided the Books and Quotes selectors. No vendor commissioned or endorsed
this work. Live model studies, distributed capacity and cross-domain validation
remain open. The public sample is synthetic and the evaluation templates are
shared across splits.
