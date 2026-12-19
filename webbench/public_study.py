"""A small, explicit live study. No API routes, credentials or user-supplied URLs."""
import argparse
import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.robotparser import RobotFileParser

import httpx
from lxml import html

# Created date, two packaging-specific anchors. Inspected against each PEP.
ANCHORS = {
    440: ("18-Mar-2013", ".postN", "python.integrator"),
    508: ("11-Nov-2015", "platform_machine", "x86_64"),
    517: ("30-Sep-2015", "prepare_metadata_for_build_wheel", "sdist_directory"),
    518: ("10-May-2016", "build-system", "semantics-version"),
    621: ("22-Jun-2020", "requires-python", "text/x-rst"),
    660: ("30-Mar-2021", "get_requires_for_build_editable", "purelib"),
    668: ("18-May-2021", "EXTERNALLY-MANAGED", "sysconfig"),
    685: ("08-Mar-2022", "dev_lint", "safe_extra"),
    723: ("04-Aug-2023", "requires-python", "tomlkit"),
    735: ("20-Nov-2023", "project.optional-dependencies", "dependency-groups"),
    740: ("08-Jan-2024", "data-provenance", "api-version"),
    751: ("24-Jul-2024", "packages.wheels.hashes", "pylock.spam.toml"),
}
PREFIX = {"html": "", "jina": "https://r.jina.ai/", "markdown": "https://markdown.new/"}
REPEAT = {"html": "", "defuddle": "https://defuddle.md/", "markdown": PREFIX["markdown"]}
COHORTS = {"pep-anchors-v1": PREFIX, "pep-anchors-v2": REPEAT}
ORIGIN = "https://peps.python.org"
AGENT = "WebBenchStudy/1.0 (+https://github.com/anuraag45/scraper/tree/webbench)"
WINDOW = 16384
DEADLINE = 5000
LIMIT = 1_500_000


def url(number):
    if number not in ANCHORS:
        raise ValueError("unknown document")
    return f"{ORIGIN}/pep-{number:04d}/"


def visible(raw, provider):
    text = raw.decode("utf-8", errors="replace")
    if provider == "html":
        tree = html.fromstring(text)
        for node in tree.xpath("//script|//style|//nav|//footer|//noscript"):
            node.drop_tree()
        text = " ".join(tree.itertext())
    return " ".join(text.split())


def offsets(text, anchors):
    # Positions refer to the compact extraction, before case or escape normalization.
    found = []
    for anchor in anchors:
        pattern = re.escape(anchor).replace("_", r"\\?_")
        match = re.search(pattern, text, flags=re.I | re.ASCII)
        found.append(len(text[:match.end()].encode()) if match else None)
    return found


def request(client, number, provider):
    source = url(number)
    start = time.perf_counter()
    record = dict(pep=number, provider=provider, source=source, status=None,
                  at=datetime.now(timezone.utc).isoformat(), error=None)
    try:
        target = ("https://defuddle.md/"+source.removeprefix("https://")
                  if provider == "defuddle" else PREFIX[provider]+source)
        with client.stream("GET", target) as response:
            record["status"] = response.status_code
            if response.status_code != 200:
                record["error"] = "http"
            else:
                raw = bytearray()
                for chunk in response.iter_bytes(16384):
                    if len(raw) + len(chunk) > LIMIT:
                        raise ValueError("payload")
                    raw.extend(chunk)
                if not raw:
                    raise ValueError("empty")
                text = visible(raw, provider)
                record.update(sha256=hashlib.sha256(raw).hexdigest(),
                              body_bytes=len(raw), text_bytes=len(text.encode()),
                              ends=offsets(text, ANCHORS[number]))
    except httpx.TimeoutException:
        record["error"] = "timeout"
    except httpx.HTTPError:
        record["error"] = "transport"
    except (ValueError, html.etree.ParserError):
        record["error"] = "invalid"
    record["ms"] = round((time.perf_counter()-start)*1000, 2)
    return record


def collect(client, delay=time.sleep, protocol="pep-anchors-v1"):
    policy = client.get(ORIGIN+"/robots.txt")
    robots = RobotFileParser()
    if policy.status_code == 200:
        robots.parse(policy.text.splitlines())
    elif policy.status_code in (404, 410):
        robots.parse([])
    else:
        raise ValueError("robots policy unavailable")
    rows, blocked = [], set()
    names = list(COHORTS[protocol])
    for i, n in enumerate(ANCHORS):
        if not robots.can_fetch(AGENT, url(n)):
            raise ValueError("source opted out")
        for name in names[i % 3:]+names[:i % 3]:
            if name in blocked:
                rows.append(dict(pep=n, provider=name, source=url(n), status=None, error="skipped"))
                continue
            delay(max(1.5, robots.crawl_delay(AGENT) or 0))
            row = request(client, n, name)
            rows.append(row)
            print(n, name, row["status"], row["error"], flush=True)
            if row["status"] in (401, 403, 429):
                blocked.add(name)
                if name == "html":
                    blocked.update(names)
        # At least four seconds between calls to the same gateway, even across rotations.
        delay(4)
    return dict(protocol=protocol, revision=os.getenv("GITHUB_SHA"),
                run=os.getenv("GITHUB_RUN_ID"), robots=policy.status_code,
                anchors={str(n): list(a) for n, a in ANCHORS.items()}, rows=rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", required=True)
    parser.add_argument("--protocol", choices=COHORTS, default="pep-anchors-v2")
    args = parser.parse_args()
    with httpx.Client(headers={"User-Agent": AGENT}, timeout=20, follow_redirects=False,
                      trust_env=False) as client:
        result = collect(client, protocol=args.protocol)
    Path(".local").mkdir(exist_ok=True)
    Path(".local/public-study.json").write_text(json.dumps(result, indent=2)+"\n")


if __name__ == "__main__":
    main()
