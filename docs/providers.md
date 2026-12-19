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
| tavily_extract | Document extraction | TAVILY_API_KEY | [Extract](https://docs.tavily.com/documentation/api-reference/endpoint/extract) |
| exa | Search | EXA_API_KEY | [Search](https://exa.ai/docs/reference/search) |
| parallel | Search | PARALLEL_API_KEY | [v1 search](https://docs.parallel.ai/api-reference/search/web) |
| tinyfish | Browser | TINYFISH_API_KEY | [TinyAgent tutorial](https://docs.tinyfish.ai/) |
| openai | JSON chat | OPENAI_API_KEY | [Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) |
| anthropic | JSON decision from Messages | ANTHROPIC_API_KEY | [Messages](https://platform.claude.com/docs/en/api/messages/create) |
| gemini | JSON generation | GEMINI_API_KEY | [Generate content](https://ai.google.dev/api/generate-content) |
| local | Loopback OpenAI-compatible model | WEBBENCH_LOCAL_MODEL=yes | [Ollama compatibility](https://docs.ollama.com/api/openai-compatibility) |

Fixture tests use handwritten minimal envelopes. They test parsing and
selected request fields, not provider availability, pricing, terms or quality.
No live paid study was run. Probe vendor responses are discarded after scoring
and hashing. Results have unknown USD cost. The attempt cap is not a dollar cap.

For private credentialed document extraction, confirm a free allowance at each
provider, set its key in the operator's process environment and set
`WEBBENCH_LIVE=yes` and `WEBBENCH_VERIFIED_FREE_PROVIDERS=firecrawl,tavily_extract`.
Run `python -m webbench.credentialed_retrieval firecrawl tavily_extract`.
The CLI sends only four curated documentation URLs to the fixed HTTPS origins,
records response hashes, byte counts, literal coverage and latency, and caps
attempts at four per selected provider across the run. Arbitrary visitor URLs
are excluded. Actual Firecrawl and Tavily calls require separately confirmed
credentials; the contracts are tested with HTTP fixtures.

On December 19, 2026, both hosted extraction providers returned genuine HTTP
200 documents containing `Example Domains` using their explicitly documented
free keyless routes. Firecrawl took 3,052 ms (882 bytes) and Tavily Extract
took 418 ms (870 bytes). The live responses passed the same adapter normalization.
See [keyless smoke evidence](../experiments/credentialed-provider-keyless-smoke.json),
[Firecrawl keyless documentation](https://www.firecrawl.dev/scrape) and
[Tavily keyless documentation](https://docs.tavily.com/documentation/keyless).
The subsequent credentialed experiment used dedicated keys in verified free
accounts, with Firecrawl limited to scraping, ten credits/day and 30-day expiry,
and Tavily limited to twenty credits/month with pay-as-you-go disabled. All
eight authenticated requests returned HTTP 200; both paths found all six expected
literals across the four documentation pages. Median gateway elapsed time was
1,857.66 ms for Firecrawl and 932.57 ms for Tavily Extract. The Firecrawl usage
dashboard showed four successful jobs and four credits consumed. Tavily's free
plan dashboard displayed zero reported plan credits immediately after the run;
its final metering may be delayed. No billing credentials or paid plans were added.
See [authenticated raw evidence](../experiments/credentialed-retrieval-v1.json).

On Windows, the verified operator credentials can be stored as binary Windows
DPAPI ciphertext scoped to the current user under the ignored `.local` directory.
Load them into the current PowerShell process for a bounded private run, without
printing their values:

```powershell
foreach ($name in 'FIRECRAWL_API_KEY','TAVILY_API_KEY') {
    $encrypted = [IO.File]::ReadAllBytes((Resolve-Path ".local/$name.dpapi").Path)
    $plain = [Security.Cryptography.ProtectedData]::Unprotect($encrypted, $null,
        [Security.Cryptography.DataProtectionScope]::CurrentUser)
    [Environment]::SetEnvironmentVariable($name, [Text.Encoding]::UTF8.GetString($plain), 'Process')
    [Array]::Clear($plain, 0, $plain.Length)
}
$env:WEBBENCH_LIVE = 'yes'
$env:WEBBENCH_VERIFIED_FREE_PROVIDERS = 'firecrawl,tavily_extract'
try { python -m webbench.credentialed_retrieval firecrawl tavily_extract }
finally {
    Remove-Item Env:FIRECRAWL_API_KEY, Env:TAVILY_API_KEY, Env:WEBBENCH_LIVE, Env:WEBBENCH_VERIFIED_FREE_PROVIDERS
}
```

The ciphertext is device/user-bound. Keep the keys in the operator environment
and confirm the free quota before each future study. No credential appears in
the public deployment, reports, or repository.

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
are deterministic synthetic labels. The report includes decision coverage,
agreement, Brier score and confidence calibration bins, as well as matched
judge agreement and per-condition routing success, regret, violations and
modeled units per successful task.

Use provider-qualified identifiers for independent judges, such as
`openai:MODEL_ID`, `anthropic:MODEL_ID`, or `gemini:MODEL_ID`. A local model may
use `local:MODEL_TAG` with a confirmed fully downloaded local server listening
on `127.0.0.1:11434`. Local mode requires `WEBBENCH_LOCAL_MODEL=yes` and rejects
cloud-labelled model tags. Hosted calls require `WEBBENCH_LIVE=yes`, credentials
and a verified spend or Free tier allowance. The optional `--judge-bias-study`
flag adds matched repeats, reversed source order, duplicate presentation,
candidate-author labels and prompt-variant checks under the same attempt cap.
The name cue measures an association with a displayed label. All model-provider
contracts and calibration calculations have offline fixture coverage. Real
model calibration and bias findings require actual authorized model runs.
