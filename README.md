# WebBench

WebBench compares web retrieval methods so engineering teams can choose tools that
meet their application's accuracy, reliability, latency and resource constraints.

- [Run a live benchmark](https://webbench-live-preview.onrender.com) — submit
  an authorized public webpage and compare two real extraction paths.
- [Public research dashboard](https://webbench-theta.vercel.app) — explore two
  recorded live studies and the synthetic routing benchmark or select Run Benchmark.
- Run custom benchmarks in a local checkout or configure a bounded public
  preview with [deployment instructions](docs/operations.md#public-preview-deployment).
- [Original JavaScript scraper](https://github.com/anuraag45/scraper/tree/main)
  — the secondary legacy branch. WebBench is the default project on GitHub.

Quality and cost depend on the workload. For example, a documentation agent
may need three exact identifiers within a strict time budget. Comparing the
same pages across paths exposes both missing facts and missed deadlines.
The published research measures those trade-offs on two distinct workloads.

The public-preview implementation uses a dedicated PostgreSQL live queue,
automatically authenticated visitor workspaces, durable execution quotas,
bounded subprocess retrieval and evidence exports. The coverage score measures
literal presence, and the two live paths use the same HTTP stack with different
text extraction strategies. See [release gap analysis](docs/public-release-gap.md)
and [security controls](SECURITY.md#public-preview).

## Try the public preview

1. Open [WebBench Live](https://webbench-live-preview.onrender.com). The free
   server may take about a minute to wake after an idle period.
2. Enter a public webpage you are authorized to retrieve, describe your objective,
   and optionally provide expected literal values as a JSON object.
3. Select the two extraction paths, deadline, byte budget and repetitions.
   Confirm your access permission and select Run Benchmark.
4. Inspect progress, the comparison table and each request's evidence. The
   workspace is created automatically and keeps your history private.
5. Download JSON, CSV or PDF, reopen your history, compare matching completed
   runs, or delete the run.

In a real public-browser verification on December 19, 2026, both extraction
paths retrieved the expected `Example Domains` heading from IANA. Direct HTTP
took 1,360 ms and LXML took 1,302 ms, including worker startup and robots checks.
The preview recorded two successful jobs in PostgreSQL. It correctly abstained
from recommending a winner with one request per path. A second browser was
denied access to the original run, and local network URL submission was rejected.

A second verification started from the original Vercel homepage and submitted
PEP 508. Both paths found `platform_machine`, with observed elapsed times of
1,405 ms and 1,083 ms. These are individual request timings, with no general
performance ranking inferred.

![Original Vercel research homepage with live benchmark navigation](docs/research-home-live.png)

![Public benchmark form from the deployed application](docs/public-builder.png)

![Public benchmark comparison and evidence from the verified IANA run](docs/public-results.png)

## Run a custom benchmark locally

The private lab accepts up to five operator-approved public URLs and compares two
local extraction paths over independent HTTP requests. It records responses,
literal coverage, failures, elapsed time, and a configuration suitable for reruns.
The recorded Vercel site serves the published studies and the live application
uses the same extraction engine with PostgreSQL-backed private workspaces.

1. Install Python 3.12 and the dependencies below.
2. Configure `WEBBENCH_CUSTOM_LIVE=yes`, an exact host allowlist in
   `WEBBENCH_LIVE_HOSTS` and a random `WEBBENCH_TOKEN` of at least 24 characters.
   Only include sources whose access terms permit your workload.
3. Start `python -m uvicorn webbench.api:app` and `python -m webbench worker` in
   separate terminals with the same environment and database file.
4. Open [the private benchmark builder](http://127.0.0.1:8000/benchmark.html).
   Enter the token, URLs, objective, optional expected literal values, deadline,
   text byte budget and repetitions. Select Run Benchmark.
5. Observe queued/running/completed requests, then inspect each evidence record.
   Export the JSON report or the CSV comparison. Use Load private history to
   reopen previous experiments. Copy the recorded configuration to rerun it.

An example URL is `https://peps.python.org/pep-0440/` with an objective to retrieve
version specifications and expected literals `{"date":"18-Mar-2013","suffix":".postN"}`.
Literal coverage measures presence within the retained text. It cannot determine
factual correctness or interpret the objective. Recommendations compare the
observed eligible paths under the selected reliability and coverage thresholds.
At least two successful requests are required before a recommendation is shown.
The lab supports direct document text and LXML main-content text. Hosted vendor
retrieval adapters, general structured extraction, expiring shares and full account recovery
are future work. Infrastructure cost is currently unmeasured.

The following screenshots are from a real local Chromium run against PEP 440.
Both paths retrieved both expected literals, in 437 ms and 409 ms respectively.
This single-document smoke test is insufficient for a provider ranking.

![Custom benchmark creation](docs/custom-builder.png)

![Real custom execution results and evidence](docs/custom-live.png)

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

[Study and failure analysis](docs/research/results.md) · [Machine-readable findings](experiments/findings.json) · [Protocol](docs/research/protocol.md)

A separate [60-case static extraction stress suite](docs/research/text-fixtures-v1.md)
tests disjoint layout families, international text, missing values, negation and
embedded instructions. The 120 measured fixture observations expose literal
coverage and distractor failures independently of the original routing study.

The [optional model evaluation harness](docs/providers.md) supports OpenAI,
Anthropic, Gemini and loopback-compatible local models, with blind grading,
calibration, disagreement, selection regret and a matched bias protocol.
The model contracts and calculations have offline tests. Hosted execution
requires explicit opt-in and confirmed free or authorized spending.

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

### Public application

```mermaid
flowchart LR
  A[Vercel research site] -->|Run Benchmark| B[FastAPI visitor workspace]
  B --> C[Session, URL and quota validation]
  C --> D[(Neon PostgreSQL queue)]
  D --> E[Bounded background evaluator]
  E --> F[Isolated pinned HTTP retrieval]
  F --> G[Literal scoring and evidence]
  G --> D
  D --> H[Private history and exports]
  H --> B
```

Render serves the browser application and one background evaluator on its Free
web instance. Neon stores run configuration, jobs, evidence and usage
reservations through verified TLS. The public Vercel dashboard contains only
published evidence. The live host may sleep when idle. Persisted queued work
resumes when the application wakes.

### Local synthetic evaluation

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
  J[Private benchmark builder] --> K[Token and URL validation]
  K --> L[SQLite live queue]
  L --> M[Worker and pinned HTTP]
  M --> N[Text and literal coverage]
  N --> L
  L --> O[Private comparison and exports]
```

A single-host evaluation service with an independent worker process. Custom
retrieval uses operator-allowlisted destinations and does not share tables with
synthetic run history. A separate opt-in gateway supports five vendor probes
and a structured model experiment.
See [operations](docs/operations.md), [provider contracts](docs/providers.md),
[security](SECURITY.md) and [legacy audit](docs/legacy-audit.md).

## Scope

Independent portfolio research. AI assistance from ChatGPT/Codex was used for
design, implementation, testing and documentation. The original repository
provided the Books and Quotes selectors. No vendor commissioned or endorsed
this work. Live model studies, distributed capacity and cross-domain validation
remain open. The public sample is synthetic and the evaluation templates are
shared across splits.
