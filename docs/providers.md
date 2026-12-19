# Provider contracts

The [keyless study](research/public-results.md) compares live document retrieval.
The separate operator-only gateway uses a small public anchor. The
[IANA source](https://www.iana.org/help/example-domains) was inspected on
2026-12-19 to confirm its location, page heading and topic. For the query
“IANA reserved example domains”, report reciprocal rank of this specific HTTPS
page in the first five hits. A missing anchor scores zero even if a different
page is useful. Scrape and browser probes check for the heading “Example Domains”
in returned text. This is a smoke metric, not an exhaustive relevance judgment.
The site may change. There is no frozen third-party page copy. Check site terms
and access permissions before any live use. Never compare these signals directly.

| Name | Operation | Credential | Contract |
|---|---|---|---|
| firecrawl | Markdown | FIRECRAWL_API_KEY | [v2 scrape](https://docs.firecrawl.dev/api-reference/endpoint/scrape) |
| tavily | Search | TAVILY_API_KEY | [Search](https://docs.tavily.com/documentation/api-reference/endpoint/search) |
| exa | Search | EXA_API_KEY | [Search](https://exa.ai/docs/reference/search) |
| parallel | Search | PARALLEL_API_KEY | [v1 search](https://docs.parallel.ai/api-reference/search/web) |
| tinyfish | Browser | TINYFISH_API_KEY | [TinyAgent tutorial](https://docs.tinyfish.ai/) |
| openai | JSON chat | OPENAI_API_KEY | [Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) |

Fixture tests use handwritten minimal envelopes. They test parsing and
selected request fields, not provider availability, pricing, terms or quality.
No live paid study was run. Probe vendor responses are discarded after scoring
and hashing. Results have unknown USD cost. The attempt cap is not a dollar cap.

## Optional paid studies

Only with an approved spend limit at the vendor, set WEBBENCH_LIVE=yes and
the appropriate credentials outside the repo. Keep these variables out of the
API and worker. An example of one operator-initiated, capped request is
`python -m webbench.vendors parallel --attempts 1`. The gateway uses fixed
origins, no redirects or environment proxies, per-provider locks, default
one-second spacing, a 1 MB decoded payload bound and a process-local circuit
that opens after three failed calls. Only 429 is retried with numeric
Retry-After up to 30 seconds. Other ambiguous failures stop to limit spend.
The attempt cap spans the gateway. Timeouts apply to HTTP operations, not a
total wall-clock deadline.

For a Chat Completions model supporting JSON mode, use
`python -m webbench.model_lab MODEL_ID --count 1 --attempts 26`.
With one model this schedules two blind grading examples plus 24 selection
conditions, subject to the attempt cap including retries. Supply multiple
model IDs before the flags to assess disagreement. Inspect .local/model-report.json.
The protocol varies evidence, order, aliases, budget and corrupted evidence.
Only selected tools and constrained votes are requested. Calibration examples
are deterministic synthetic labels. Identity masking does not prevent
inference from descriptions. Verbosity, self-preference and prompt sensitivity
are untested. Never infer live judge accuracy from the scripted abstainer test.
