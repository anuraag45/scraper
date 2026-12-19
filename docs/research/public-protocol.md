# Predeclared study · PEP retrieval

Can an agent recover a document date and two packaging identifiers within a
5 second retrieval budget? Compare direct HTML plus lxml with two hosted
Markdown services on the exact same 12 Python packaging PEPs. The fixed
anchor list in webbench/public_study.py was curated from the public
[PEP index](https://peps.python.org/) before any provider calls.
The individual document URLs are recorded with the measurements.
These are historical proposals, not necessarily active specifications.

Primary metric is all three anchors present within 5,000 ms of initiating a
request. Secondary metrics are all anchors anywhere, all within the first
16 KiB of compact text, and median elapsed time among HTTP 200 responses
with usable bodies. Report each document and matched wins and losses.
A failed or skipped request cannot fulfill a task. Separate skipped and
attempted counts, and never infer a provider speed from skipped requests.
A source-side missing anchor invalidates a claim of loss relative to HTML.

Run once, sequentially in a rotating order. No retries, no secret keys, no
paid quota. Respect source robots policy and stop on access or quota refusal.
Use an HTTP read timeout of 20 seconds, a 1.5 MB decoded response cap and
no redirects. Reuse one HTTP client. Record wall time including parsing and
hashing. Normalize whitespace, accept case differences and escaped underscores.
Persist SHA-256 and first occurrence end offsets, not returned page text.

Expect direct retrieval to be sufficient on static documents. Prefer a
hosted tool only if it recovers more on-time documents or materially improves
usable context coverage. Treat a tie as a reason to keep the simpler path.
This is a descriptive single-host sample. It cannot measure general web
quality, semantic comprehension, long-run uptime, billing or model accuracy.

Provider interfaces: [Jina Reader](https://jina.ai/reader/) and
[Markdown.new](https://markdown.new/). Both document keyless access. Keep
manual reruns infrequent and recheck the current limits.
