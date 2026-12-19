# Security boundary

Run the local synthetic harness on a trusted workstation. The Compose port is
bound to loopback. Synthetic reads including evidence are accessible to local
users. Do not put real customer data in the synthetic harness. Local HTTP writes require WEBBENCH_TOKEN of at least 24 characters,
a bounded body and a process-level rate limit. Set a random token. No CORS
permissions are granted. Keep the API private even with the token.

The synthetic API accepts no URLs, arbitrary HTML, filesystem paths, code, remote
provider names or model prompts. Pagination resolves local keys only. The
dashboard uses text nodes and a same-origin CSP. Export is JSON. Do not
render returned page strings as HTML or paste untrusted text into a spreadsheet.
Swagger and ReDoc use external assets and are excluded from the dashboard CSP.
The CLI replay path is operator supplied. Only use trusted bounded files.

The local private custom live lab is disabled by default and requires a shared token
on reads and writes plus explicit authorization of exact hostnames. It rejects
credential-bearing URLs, disallowed schemes and ports, checks DNS results for
public addresses, connects to a pinned address while validating HTTPS against
the original hostname, and validates every redirect and robots policy. It caps
body size, uses a single active request, and stores text for private inspection.
CSV cell prefixes are escaped and the dashboard renders retrieved text with
text nodes. The public preview adds the controls described below.

## Public preview

Public mode is a separate opt-in configuration with mandatory durable PostgreSQL
and a server-only signing secret. Visitors receive an anonymous, seven-day
authenticated workspace credential as a Secure, HttpOnly, SameSite=Strict cookie.
API clients can obtain a signed bearer token. This isolates browser workspaces at
the database query boundary; it is not a username/password or recovery system.
Same-origin checks protect cookie-authenticated mutations. Public mode disables
synthetic run writes. Each workspace may access, cancel, delete or export only its
own runs. Requests are rate-limited, and daily global, workspace, connection-source
and hostname quotas reserve every intended job transactionally, including cancelled
jobs. The public configuration allows four jobs per run and one active job globally.

Public URL entry accepts conventional public HTTP(S) DNS hostnames, default
ports and no credentials/fragments. Direct IP, local/internal names, mixed
public/private DNS results, reserved IPv4/IPv6, IPv6 transition addresses and
redirects to other hostnames or from HTTPS to HTTP are rejected. Each socket
connects to a previously checked literal address with peer verification and TLS
hostname verification. Redirects are checked again and must respect robots
rules. HTTP response type, headers, decoded input size and retained text are
bounded. Retrieval runs in a separate subprocess with no database or session
credentials in its environment; a wall-clock deadline terminates the child.
The Linux subprocess also has address-space and CPU limits. This preview uses
no arbitrary browser automation or hosted vendor credentials. Platform-level
network ACLs and hardened container isolation are not available on the selected
free service. Any future browser/provider integration must add independently
verified outbound controls before it can execute user-submitted URLs.

Public results are retained for up to seven days after completion with cleanup
on worker wake, and can be deleted by the owning workspace. An already started
request may complete after cancellation, but its result cannot be committed and
its lease prevents concurrent retrieval. No provider fees are paid. The free
preview may sleep or suspend at free-tier limits; durable jobs can resume after
the next request. Report security issues privately to the repository owner.

The gateway is separate, uses fixed HTTPS provider origins, disables redirects
and cannot fetch response links. The downstream service operates under its
own network policy. Restrict egress at deployment. A prompt asking a judge to
ignore instructions is imperfect protection. The judge receives no tools or
secrets, and its votes never trigger deployments, purchases or arbitrary code.

Report issues privately to the repository owner. Include the revision,
minimal synthetic reproduction and expected behavior. Never include tokens.
