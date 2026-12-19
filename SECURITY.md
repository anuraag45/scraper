# Security boundary

Run on a trusted workstation. The Compose port is bound to loopback. All reads
including evidence are accessible to local users. Do not put real customer
data here. HTTP writes require WEBBENCH_TOKEN of at least 24 characters,
a bounded body and a process-level rate limit. Set a random token. No CORS
permissions are granted. Keep the API private even with the token.

The API accepts no URLs, arbitrary HTML, filesystem paths, code, remote
provider names or model prompts. Pagination resolves local keys only. The
dashboard uses text nodes and a same-origin CSP. Export is JSON. Do not
render returned page strings as HTML or paste untrusted text into a spreadsheet.
Swagger and ReDoc use external assets and are excluded from the dashboard CSP.
The CLI replay path is operator supplied. Only use trusted bounded files.

The gateway is separate, uses fixed HTTPS provider origins, disables redirects
and cannot fetch response links. The downstream service operates under its
own network policy. Restrict egress at deployment. A prompt asking a judge to
ignore instructions is imperfect protection. The judge receives no tools or
secrets, and its votes never trigger deployments, purchases or arbitrary code.

Report issues privately to the repository owner. Include the revision,
minimal synthetic reproduction and expected behavior. Never include tokens.
