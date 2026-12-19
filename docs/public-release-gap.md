# Public release gap analysis

Baseline: `12c920b`. The baseline suite passed 33 tests on Windows. The preceding GitHub Actions run also passed its Python 3.12, browser, Docker and dependency checks. This inventory records the starting state and the release priority.

| Original specification | Existing implementation and test evidence | Remaining gap |
|---|---|---|
| Live builder, comparisons, progress, cancellation, JSON/CSV | `webbench/static/benchmark.*`, `webbench/live_lab.py`, `tests/test_live_lab.py`, `scripts/live_browser.py` | Shared operator token, no visitor workspace, no public URL policy, no PDF or expiring share links |
| Safe URL retrieval | `webbench/live_fetch.py` and DNS rejection test | Allowlist only, synchronous DNS/HTTP can exceed deadline, IP transition ranges and redirect cases need additional coverage |
| Persistence, idempotency and jobs | `webbench/store.py`, `webbench/live_lab.py`, queue recovery tests | SQLite on one host, no durable cloud database, in-app worker lifecycle and scoped quotas required |
| Authentication and tenancy | `webbench/api.py`, live API tests | Operator bearer token grants access to all live history; public tenant isolation required |
| Provider directory and contracts | `webbench/vendors.py`, `tests/test_vendors.py`, `docs/providers.md` | Local direct and LXML paths only in custom lab. Hosted probes are operator-only; pricing, credentials and live contracts remain unverified |
| Evaluation and research | `webbench/retrieval.py`, `webbench/data.py`, `webbench/analysis.py`, `tests/test_data.py`, `tests/test_queue.py` | Four synthetic suites and calibrated policy experiment exist; more independent real domains, search-specific and structured extraction suites remain |
| Ground truth and judged evaluation | `webbench/judge.py`, `webbench/model_lab.py`, `tests/test_vendors.py` | Literal checks and deterministic synthetic labels exist. Live multi-model judges and human label versioning are missing |
| Continuous evaluation and drift | `webbench/__main__.py`, `webbench/analysis.py`, `tests/test_queue.py` | CLI synthetic scheduling and paired regression detection exist. Persistent per-user live schedules and alert lifecycle remain |
| Agent interfaces | `webbench/api.py`, `tests/test_api.py` | Synthetic results API and live API exist; tenant-specific API access and versioned live recommendations need release verification |
| Synthetic generation and optimization | `webbench/data.py`, `webbench/analysis.py`, `experiments/findings.json` | 720 generated cases and independent development/calibration/holdout splits. New independent templates, languages and external validity remain |
| Research UI | `webbench/static/index.html`, `webbench/static/live.html`, `scripts/static_site.py` | Existing public static site is verified. Preserve it until the new app is tested |
| Deployment | `Dockerfile`, `compose.yaml`, `.github/workflows/check.yml` | Local Compose and static export only. Need free web service, dedicated persistent database, real browser verification, and explicit spending limits |

## Release architecture and service limits

- A single FastAPI web service runs one bounded background evaluator and shares a durable PostgreSQL live queue. The existing SQLite research harness remains available locally. This avoids a paid worker, Redis, and a distributed architecture for the first demonstration.
- [Render free web service](https://render.com/docs/free) supports Python and Docker, spins down after inactivity, and cannot mount persistent disks. Its free PostgreSQL expires after 30 days and requires an independent durable alternative. The free workspace hours and bandwidth are shared, so billing settings must be checked before any deployment.
- [Neon free PostgreSQL](https://neon.com/docs/introduction/plans) supports persistent storage (1 GB per project), 100 compute-unit hours and 5 GB public transfer per project. It is a better fit for the persistent live queue than an expiring database. A dedicated project and TLS connection string are required. Existing unrelated databases must not be reused.
- A free web service cannot guarantee uninterrupted scheduled execution after idle suspension. Queue state survives in PostgreSQL and resumes when a visitor wakes the service. Continuous unattended scheduled research requires additional authorized infrastructure.

Priority is the public user path, with bounded retrieval, independently authenticated workspaces, durable quotas, run recovery, progress, evidence and exports. Research extensions remain separate from the release path.

## Verified public release evidence

The public application is deployed at [WebBench Live](https://webbench-live-preview.onrender.com)
on a Free Render web service with a dedicated Free Neon PostgreSQL 16 project in Oregon.
The Render workspace had no payment card on file and Neon reported a Free organization.
The public site keeps the static Vercel research dashboard available separately.

The deployed HTTPS browser smoke test submitted `www.iana.org/help/example-domains`
and observed two successful independent requests. Direct HTTP took 1,359.82 ms;
LXML main-content extraction took 1,302.18 ms. Both returned the expected literal
heading. PostgreSQL independently reported two completed job rows. A fresh browser
session could reopen its own history and download JSON and CSV; an independent
browser was denied access, and a loopback URL was rejected. The mobile layout
passed the horizontal-overflow check. These observations establish the visitor
workflow, not a ranking or a factual-accuracy evaluation.

The [initial public CI run](https://github.com/anuraag45/scraper/actions/runs/50466977567)
passed the full 46-case suite including the disposable PostgreSQL service, browser
tests, Docker and dependency audit. Certificate verification on the first hosting
attempt was corrected by explicitly configuring the Mozilla CA bundle without
relaxing hostname verification. The deployed source revision for the successful
browser test was `986da2156a7148fdfa3cbd524801cd4a6ad99bfd`.

Follow-up implementation adds authenticated PDF reports, matched historical reruns
and content-change comparisons, model contracts for OpenAI, Anthropic, Gemini and
local endpoints, confidence calibration and controlled bias perturbations, and
a separately seeded 60-case static stress suite. These augment the interactive
release and the original evidence. Remaining gaps include credentialed retrieval
providers and live model measurements, versioned human review, independently
verified real-domain datasets, expiring report shares, unattended per-user live
schedules, full user account recovery, stronger infrastructure isolation for
browser providers, and measured broad production capacity.

## Extension from `0b8c350`

| Requirement | Implementation and verification | Remaining limit |
|---|---|---|
| Actual free-tier Gemini evaluation | `webbench/real_eval.py`, three `experiments/real-source-gemini*.json` records | 16 successful answer evaluations and eight judge decisions; 3.8 Flash failed; wider datasets and independent annotators needed |
| Cleaner model comparisons | Exact answer and citation, operational coverage, unsupported-claim proxy, gateway timing, token counts and published price estimates | Eight curated source-backed questions are insufficient for statistical model ranking |
| Versioned review | `webbench/live_extensions.py`, `tests/test_public_live.py`, `scripts/public_browser.py` | User reviews calibrate the literal baseline; independent human model grading cohort remains open |
| Credentialed extraction | `webbench/credentialed_retrieval.py`, `webbench/vendors.py`, fixture contract in `tests/test_vendors.py`, eight actual HTTP 200 requests recorded in `experiments/credentialed-retrieval-v1.json` | Dedicated capped Free-tier account credentials remain private to the operator; broader domain coverage and public vendor routing remain open |
| Expiring shares | Hashed capability tokens, summary-only snapshot, revocation and expiry, isolated browser reader | Share links intentionally exclude raw evidence and private source information |
| Persistent scheduling | PostgreSQL schedule records, transactional dispatch preserving quotas, daily GitHub Actions trigger | Best effort; missed runs have no backlog catch-up, seven-day workspace expiry |
| Visitor onboarding | Ready-made example and browser-verified review, share, schedule and export flows | No account recovery or long-term workspace retention |

The complete feature-branch CI passed on `73d905d` ([run](https://github.com/anuraag45/scraper/actions/runs/50471693389)).
Render deployed that revision on its existing Free service. A deployed Chromium
test followed the original Vercel research homepage's Run Benchmark link and
submitted PEP 621. The two independent requests returned the expected literal
`requires-python` in 1,692.04 ms and 1,278.57 ms. The test verified all new workspace
flows and existing exports, local-network rejection and tenant isolation.
The [production scheduler workflow](https://github.com/anuraag45/scraper/actions/runs/50472385746)
also passed a manually dispatched authenticated tick. Scheduled due-job
dispatch and duplicate prevention passed both SQLite and PostgreSQL integration
tests. The first naturally scheduled production tick remains unobserved.
