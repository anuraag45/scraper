# Engineering evidence

[Role reviewed](https://www.ycombinator.com/companies/openbenchmarks/jobs/ZCHAmPD-founding-engineer-ai-backend-remote-india).
The listing describes research and engineering themes. This implementation is
one independent interpretation of them.

| Competency | Inspect | Evidence and boundary |
|---|---|---|
| Domain design and ground truth | webbench/data.py, tests/test_data.py | Four suites, generated labels, evidence references, 720 hashed queries |
| Scoring | webbench/retrieval.py, experiments/control.json.gz | Set relevance, evidence completeness, field and ranking diagnostics |
| Autonomous evaluation | webbench/store.py, tests/test_queue.py | Concurrent leases, termination, restart, retries, dead jobs, idempotency and backup on one host |
| Vendor APIs | webbench/vendors.py, tests/test_vendors.py | Five bounded probe contracts. No live throughput claims |
| Live retrieval | webbench/public_study.py, webbench/public_report.py | [Public study](research/public-results.md) with paired PEP results and latency |
| LLM judging | webbench/judge.py, webbench/model_lab.py | Blind rubric, abstention, schema rejection, disagreement. Scripted tests only |
| Drift | webbench/analysis.py, experiments/fault.json.gz | Paired bootstrap on task success, two injected regressions |
| Tool choice and ML | webbench/analysis.py, experiments/findings.json | Rules, cost cap, calibration lookup and shallow classifiers on held-out tasks |
| Model behavior | webbench/model_lab.py | Six paired conditions implemented. LLM experiment unexecuted |
| Synthetic data | experiments/manifest.json, docs/research/protocol.md | Versioned generation and pilot amendment |
| Controlled improvement | webbench/analysis.py, tests/test_queue.py | Bounded policy tuning with veto. No self-modifying production code |
| Agent interface | webbench/api.py, tests/test_api.py | Machine-readable evidence, history and conservative recommendation with abstention |

## Remaining work

The main unresolved risk is external validity. Collect licensed snapshots
from independent publishers with dual annotation and split by publisher
before generalizing beyond the PEP sample. Paid benchmarks need credentials,
approved spending and provider-specific retention terms. The current design
has no distributed queue, multi-tenant isolation, raw vendor archive, browser
retrieval baseline, rolling latency/cost/judge alerts, production deployment
or evidence of LLM behavior. The dashboard is vanilla JS. Tests use unittest.
See [operations](operations.md) for the rationale.
