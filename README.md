# WebBench

WebBench compares web retrieval methods so engineering teams can choose tools that
meet their application's accuracy, reliability, latency and resource constraints.

- [Run a live benchmark](https://webbench-live-preview.onrender.com) — submit
  an authorized public webpage and compare two real extraction paths.
- [Public research dashboard](https://webbench-theta.vercel.app) — explore two
  recorded live studies and the synthetic routing benchmark or select Run Benchmark.
- If the live preview is starting, open the [recorded benchmark screenshot](docs/public-results.png) and [synthetic study results](docs/research/results.md). These are available directly from GitHub without the preview backend.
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

## Bulk data infrastructure

The Python operator CLI generates and ingests a reproducible 100,000-record
corpus with PostgreSQL COPY, exercises its two operator queries against two
index configurations, and crawls an authorized origin with bounded concurrency,
robots rules, retry backoff and durable checkpoints.

Start with the [benchmark report](BENCHMARK_REPORT.md) for measured results and
their scope, or see the [architecture and runbook](docs/data-infrastructure.md)
to reproduce the isolated Linux workload. Raw evidence is in
[benchmarks/infra](benchmarks/infra). Existing benchmark builders and published
research are available below.

## Try the public preview

1. Open [WebBench Live](https://webbench-live-preview.onrender.com). The free
   server may take about a minute to wake after an idle period.
2. Select **Load a Python documentation example** for a ready-to-run first benchmark,
   or enter an authorized public webpage and your own objective. Expected literal
   values are optional.
3. Select the two extraction paths, deadline, byte budget and repetitions.
   Confirm your access permission and select Run Benchmark.
4. Inspect progress, the comparison table and each request's evidence. The
   workspace is created automatically and keeps your history private.
5. Download JSON, CSV or PDF, reopen your history, compare matching completed
   runs, review evidence with versioned judgments, create a revocable 24-hour
   summary link, or schedule daily repetitions within the workspace's seven-day lifetime.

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

The extension release (`73d905d`) passed [all CI stages](https://github.com/anuraag45/scraper/actions/runs/50471693389)
and a fresh deployed Chromium workflow starting on the Vercel homepage. A real
submission of PEP 621 retrieved `requires-python` on both paths. Direct HTTP took
1,692 ms and LXML 1,279 ms, both with full literal coverage. The browser verified
history, human review, anonymous share viewing and revocation, daily schedule
creation and cancellation, JSON/CSV/PDF, mobile layout, unrelated-workspace
isolation, and rejected loopback URL submission.

![Updated public benchmark builder with first-run example](docs/public-builder-v2.png)

![Updated production benchmark evidence, review and report-sharing controls](docs/public-results-v2.png)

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
At least five successful measured requests per eligible path are required for a descriptive recommendation. Public previews pool completed runs with identical configuration in the same workspace, including matching earlier runs retained for up to a week. With four requests per run and eight per workspace per day, a two-path comparison needs multiple quota windows. Run statistics stay separate. The JSON field `recommendation_summary` shows the pooled sample. Deleting or expiring earlier runs can change the recommendation. Private runs support up to forty requests including optional warmups.

The [measurement contract](docs/operations.md#live-benchmark-measurement-contract) documents URL-specific expected strings, UTF-8 budgets, latency percentiles, quality proxies and optional private AI assessment. A controlled 60,022-byte extracted Unicode document placed the expected literal beyond the former 16 KiB public limit. Both providers retained 16,383 bytes and achieved 0% coverage under that old budget. At 50,000 bytes both retained 49,999 bytes and achieved 100% coverage. The missing byte is a partial UTF-8 character removed at the boundary. These are deterministic fixture observations, not live timing measurements.

On December 21, 2026, the deployed browser submitted PEP 621 with a 50,000-byte budget and URL-specific expectations. PostgreSQL independently confirmed both completed requests had 100% literal coverage. Direct HTTP retained 25,515 of 25,515 extracted bytes (1,195 ms), and LXML retained 23,962 of 23,962 extracted bytes (1,187 ms), from 85,218-byte HTTP bodies. The earlier production run retained 16,384 bytes for both paths. This verifies removal of the old cap; individual timings are not a general ranking. The optional AI assessment smoke test returned HTTP 401 from Gemini using the previously confirmed key, then HTTP 429 with a newly confirmed Free-tier key. Both attempts stopped without an AI score. Its contract checks passed with controlled responses, and deterministic benchmarking remains independently available. [AI attempt evidence](experiments/live-quality-ai-confirmed-smoke.json).

A second production browser run completed both providers (1,384 ms and 1,492 ms), verified report downloads, private history, review, sharing and revocation, scheduling, mobile layout and workspace isolation. The [GitHub integration suite](https://github.com/anuraag45/scraper/actions/runs/50753527564) passed all 61 tests, including the disposable PostgreSQL service, browser fixtures, Docker and dependency audit.

![Production comparison and request evidence with the revised measurement contract](docs/public-results-measurements.png)
The lab supports direct document text and LXML main-content text. The private operator
gateway also supports credentialed Firecrawl and Tavily extraction on a curated public
corpus. General structured extraction and full account recovery remain open.
Infrastructure cost is currently unmeasured.

The documented free keyless routes of Firecrawl and Tavily Extract both returned
the expected IANA document heading in real smoke tests (3,052 ms and 418 ms).
We then authenticated both adapters with dedicated, capped credentials on verified
free accounts and ran the same four documentation pages. Each found all six
expected literals.

| Credentialed path | Successful requests | Expected literals | Median elapsed time |
|---|---:|---:|---:|
| Firecrawl | 4/4 | 6/6 | 1,858 ms |
| Tavily Extract | 4/4 | 6/6 | 933 ms |

Firecrawl's dashboard confirmed four free credits used. Tavily's dashboard
showed its free Researcher plan with pay-as-you-go disabled and zero reported
plan credits immediately after the calls. The sample is too small to rank
general provider performance. Credentials are restricted to private operator
execution. See the [credentialed evidence](experiments/credentialed-retrieval-v1.json),
[keyless evidence](experiments/credentialed-provider-keyless-smoke.json), and
[secure adapter instructions](docs/providers.md).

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

### Sensitivity to modeled Verify price

`python -m scripts.price_sensitivity` reprices the [saved synthetic decisions](experiments/prices-20261226T190414867162Z.json) without changing routing or success counts. Other prices stay fixed. At the lowest tested price Always Verify is cheaper. These are hypothetical prices.

| Verify units per call | Evidence total | Always Verify total |
|---:|---:|---:|
| 1 | 340 | 240 |
| 3 | 540 | 720 |
| 6 | 840 | 1440 |
| 12 | 1440 | 2880 |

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

### Real Gemini reference evaluation

On December 19, 2026, we sent eight matched questions based on four public
documentation sources (IANA example domains and Python PEPs 440, 508 and 621)
to two Gemini Flash-Lite models using an owner-confirmed Free-tier project.
Each model received the same short source abstracts and exact-answer/citation
instructions, including two insufficient-evidence cases. Calls had fixed attempt
caps and enabled neither grounding nor external tools.

| Model | Valid responses | Exact answer + citation | Unsupported answers | Median latency | Free-tier text fee |
|---|---:|---:|---:|---:|---:|
| Gemini 3.5 Flash-Lite | 8/8 | 7/8 (87.5%) | 0 | 3,944 ms | $0 |
| Gemini 3.1 Flash-Lite | 8/8 | 7/8 (87.5%) | 0 | 3,911 ms | $0 |
| Gemini 3.8 Flash | 0/8 | unavailable | unavailable | — | unknown |

Both Flash-Lite models supplied a source URL on one correct null answer, which
failed the strict citation rule. The unsupported answer count is a narrow
hallucination proxy. Gateway elapsed time includes request spacing and network
overhead. The 3.8 Flash endpoint encountered timeouts/HTTP errors and the circuit
breaker prevented further attempts. The recorded successful-response token usage
would cost approximately $0.000881 and $0.000618 respectively at the published
standard paid rates. Free-tier status was confirmed by the credential owner.
See [Google pricing](https://aistudio.google.com/docs/pricing) and the
[initial raw report](experiments/real-source-gemini-v1.json),
[follow-up raw report](experiments/real-source-gemini-3.1-v1.json).

A separate eight-candidate judge calibration with Gemini 3.5 Flash-Lite achieved
7/8 agreement, Brier score 0.125 and expected calibration error 0.125. The judge
reported confidence 1.0 for all eight decisions. Labels are designed deterministic
reference answers, and independent human labels have yet to be collected. The
[judge evidence](experiments/real-source-gemini-judge-v1.json) records each decision.
These small, curated tests do not establish broad model rankings or general
hallucination rates. Public visitor runs use live retrieval and human review;
model credentials remain in the private operator environment.

Reproduce a bounded study with `WEBBENCH_LIVE=yes`, a verified free-tier
`GEMINI_API_KEY` in the environment, and
`python -m webbench.real_eval --free-tier-confirmed --models gemini-3.5-flash-lite gemini-3.1-flash-lite --out .local/model-comparison.json`.
Use `--judge gemini-3.5-flash-lite` for the calibration experiment.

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
  D --> I[Versioned reviews and summary shares]
  J[Daily GitHub Actions trigger] --> C
```

Render serves the browser application and one background evaluator on its Free
web instance. Neon stores run configuration, jobs, evidence and usage
reservations through verified TLS. The public Vercel dashboard contains only
published evidence. The live host may sleep when idle. Persisted queued work
resumes when the application wakes.
Persistent daily schedules use the same quotas and expire with the workspace.
The authenticated GitHub Actions trigger uses a separate secret and standard
free public-repository runners. Scheduled execution is best-effort.
The [production scheduler dispatch](https://github.com/anuraag45/scraper/actions/runs/50472385746)
completed successfully; due-job dispatch and duplicate prevention were verified
in the integration suite.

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
this work. Independent human-review cohorts, larger real-domain datasets and
distributed capacity remain open. Synthetic evaluation templates are shared
across splits. The real model reference study uses curated source abstracts.

## Automatic deployments

The webbench branch deploys the static research dashboard to Vercel and the live API to Render. Vercel publishes only the validated static archive. Render runs the Python application.
