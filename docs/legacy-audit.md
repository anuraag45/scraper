# Audit · 47d7627507da5703d56f1a50d3b381867494c2f5

The GitHub tree had 15 files. Checked out by blob via the GitHub connector.
All root JS passed Node 24 syntax checks. No test script. Startup stopped at
missing Express. Offline npm ci failed ENOTCACHED, so runtime parity and advisory
status are unknown. An offline audit without an advisory feed is not clearance.

* server.js expects ../frontend but HTML lives at root. client.zip contains an
  unrelated inventory client. SQLite has zero runs and zero items. Omit these
  artifacts in the replacement tree. They remain in upstream history.
* scraper.js duplicates books.js and quotes.js with different null, category and
  tag semantics. Live parser selection uses substring matching. Next links and
  redirects lack destination checks. No bounded page count or response size.
  All errors retry twice at fixed delays, even permanent failures.
* Unrestricted CORS, reads, writes and deletion. Some script.js fields are
  escaped but history.html and results.html interpolate data as HTML. Exports
  include raw spreadsheet cells. Run paths and exception messages can leak.
* Sort columns are allowlisted and parameters bound. However runs and items do
  not commit together, foreign key enforcement isn't explicitly enabled,
  asynchronous insert errors go unchecked and deletion reports early.
* Replace URL input with fixture IDs. Keep selector behavior in Python, pagination
  over fixture pages, history, progress and JSON evidence. Retire arbitrary
  fetching, spreadsheet/PDF exports and unauthenticated deletion. Do not deploy
  the retired server. This is a source review, not a penetration test.

Reviewed both commits reachable from the original main. The earlier tree is
a subset of the last one. A basic pattern check of those files including
archive entries found no common private-key headers, long provider tokens
or quoted credential assignments. It cannot rule out all secrets. No
pre-existing LICENSE was present. The new project uses MIT and does not
bundle third-party libraries or relicense the removed inventory archive.
