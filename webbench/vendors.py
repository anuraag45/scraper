"""Metered provider probes. No user-controlled destinations or autonomous paid jobs."""
import json
import os
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from uuid import uuid4
from urllib.parse import urlsplit

import httpx

from .data import digest

TARGET = "https://www.iana.org/help/example-domains"
QUERY = "IANA reserved example domains"
ENDPOINTS = {
    "firecrawl": ("scrape", "https://api.firecrawl.dev/v2/scrape"),
    "tavily": ("search", "https://api.tavily.com/search"),
    "tavily_extract": ("scrape", "https://api.tavily.com/extract"),
    "exa": ("search", "https://api.exa.ai/search"),
    "parallel": ("search", "https://api.parallel.ai/v1/search"),
    "tinyfish": ("browser", "https://agent.tinyfish.ai/v1/automation/run-sse"),
    "openai": ("model", "https://api.openai.com/v1/chat/completions"),
    "anthropic": ("model", "https://api.anthropic.com/v1/messages"),
    "gemini": ("model", "https://generativelanguage.googleapis.com/v1beta/models"),
    "local": ("model", "http://127.0.0.1:11434/v1/chat/completions"),
}


def payload(name):
    return {
        "firecrawl": {"url": TARGET, "formats": ["markdown"]},
        "tavily": {"query": QUERY, "max_results": 5},
        "tavily_extract": {"urls": [TARGET], "extract_depth": "basic"},
        "exa": {"query": QUERY, "numResults": 5, "contents": {"text": True}},
        "parallel": {"search_queries": [QUERY], "max_results": 5},
        "tinyfish": {"url": TARGET, "goal": "Read only. Return the page heading as JSON."},
    }[name]


def normalize(name, raw, target=TARGET):
    if name == "tinyfish":
        for line in raw.decode().splitlines():
            if line.startswith("data:"):
                event = json.loads(line[5:].strip())
                if event.get("type") == "COMPLETE" and event["status"] == "COMPLETED":
                    return [{"url": TARGET, "text": json.dumps(event["result"])}]
        raise ValueError("missing completion")
    doc = json.loads(raw)
    if name in ("openai", "local"):
        return json.loads(doc["choices"][0]["message"]["content"])
    if name == "anthropic":
        if doc.get("stop_reason") in ("max_tokens", "refusal", "tool_use"):
            raise ValueError("incomplete model decision")
        return json.loads("".join(part["text"] for part in doc["content"] if part["type"] == "text"))
    if name == "gemini":
        candidate = doc["candidates"][0]
        if candidate.get("finishReason") not in (None, "STOP"):
            raise ValueError("incomplete model decision")
        return json.loads("".join(part["text"] for part in candidate["content"]["parts"]
                                  if "text" in part and not part.get("thought")))
    if name == "firecrawl":
        if doc["success"] is not True:
            raise ValueError("scrape failed")
        text = doc["data"]["markdown"]
        if not isinstance(text, str) or not text.strip():
            raise ValueError("empty document")
        if doc["data"].get("metadata", {}).get("sourceURL", target) != target:
            raise ValueError("unexpected source")
        return [{"url": target, "text": text}]
    if name == "tavily_extract":
        rows = doc["results"]
        if len(rows) != 1 or rows[0]["url"] != target or not isinstance(rows[0]["raw_content"], str) or not rows[0]["raw_content"].strip():
            raise ValueError("missing or unexpected source")
        return [{"url": target, "text": rows[0]["raw_content"]}]
    hits = []
    for r in doc["results"]:
        text = {"tavily": lambda: r["content"], "exa": lambda: r["text"],
                "parallel": lambda: " ".join(r["excerpts"])}[name]()
        if not isinstance(text, str) or not isinstance(r["url"], str):
            raise ValueError("invalid result")
        hits.append({"url": r["url"], "text": text})
    return hits


def probe_score(operation, data):
    """One curated public anchor. Never combined with the synthetic suites."""
    if data is None:
        return None
    if operation == "search":
        for rank, item in enumerate(data[:5], 1):
            source = urlsplit(item["url"])
            if (source.scheme, source.netloc, source.path.rstrip("/")) == (
                    "https", "www.iana.org", "/help/example-domains"):
                return {"reciprocal_rank_at_5": 1/rank}
        return {"reciprocal_rank_at_5": 0}
    text = " ".join(item["text"] for item in data).casefold()
    return {"heading_present": "example domains" in text}


class Gateway:
    """One active call per provider, bounded global slots and hard attempt cap."""

    def __init__(self, *, attempts=0, transport=None, spacing=1.0, timeout=25):
        self.remaining = attempts
        self.transport = transport
        self.spacing = spacing
        self.timeout = timeout
        self.lock = threading.Lock()
        self.lanes = {k: threading.Lock() for k in ENDPOINTS}
        self.next = dict.fromkeys(ENDPOINTS, 0.)
        self.failures = dict.fromkeys(ENDPOINTS, 0)

    def batch(self, names):
        with ThreadPoolExecutor(max_workers=4) as pool:
            return list(pool.map(self.call, names))

    def call(self, name, model_body=None, *, retrieval_url=None):
        operation, url = ENDPOINTS[name]
        if operation == "model":
            body = model_body
            if not body:
                raise ValueError("model input required")
            if name == "gemini":
                body = dict(body)
                model = body.pop("model", "")
                if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}", model):
                    raise ValueError("invalid Gemini model identifier")
                url += f"/{model}:generateContent"
        else:
            body = payload(name)
            if retrieval_url is not None:
                # Only curated public benchmark pages, never a public workspace submission.
                from .real_eval import CASES
                if name not in ("firecrawl", "tavily_extract") or retrieval_url not in {case[0] for case in CASES}:
                    raise ValueError("unsupported credentialed retrieval target")
                if name == "firecrawl":
                    body = {"url": retrieval_url, "formats": ["markdown"]}
                else:
                    body = {"urls": [retrieval_url], "extract_depth": "basic"}
        record = dict(provider=name, operation=operation, request_id=uuid4().hex,
                      timestamp=datetime.now(timezone.utc).isoformat(),
                      fingerprint=digest([url, body]), usd=None, status=None, attempts=0,
                      error=None, data=None)
        key = os.getenv(("TAVILY" if name == "tavily_extract" else name.upper())+"_API_KEY")
        if self.transport is None:
            if name == "local":
                if os.getenv("WEBBENCH_LOCAL_MODEL") != "yes" or "cloud" in str(body.get("model", "")).lower():
                    raise PermissionError("requires a local-only model opt-in")
            elif not key or os.getenv("WEBBENCH_LIVE") != "yes":
                raise PermissionError("requires explicit live opt-in and key")
            if (retrieval_url is not None or name == "tavily_extract") and (os.getenv("WEBBENCH_PUBLIC") == "yes" or name not in os.getenv("WEBBENCH_VERIFIED_FREE_PROVIDERS", "").split(",")):
                raise PermissionError("credentialed retrieval requires a private operator and verified free provider")
        key = key or "fixture"
        headers = ({"Authorization": "Bearer "+key} if name in ("openai", "tavily", "tavily_extract", "firecrawl")
                   else {"x-api-key": key})
        if name == "anthropic":
            headers["anthropic-version"] = "2026-10-21"
            workspace = os.getenv("ANTHROPIC_WORKSPACE_ID")
            if workspace:
                headers["anthropic-workspace-id"] = workspace
        if name == "gemini":
            headers = {"x-goog-api-key": key}
        if name == "local":
            headers = {"Authorization": "Bearer ollama"}
        start = time.monotonic()
        with self.lanes[name], httpx.Client(timeout=self.timeout, transport=self.transport,
                                            follow_redirects=False, trust_env=False) as client:
            if self.failures[name] >= 3:
                record["error"] = "circuit_open"
            else:
                for attempt in range(3):
                    with self.lock:
                        if self.remaining <= 0:
                            record["error"] = "attempt_cap"
                            break
                        self.remaining -= 1
                    time.sleep(max(0, self.next[name]-time.monotonic()))
                    self.next[name] = time.monotonic()+self.spacing
                    record["attempts"] += 1
                    try:
                        with client.stream("POST", url, headers=headers, json=body) as res:
                            record["status"] = res.status_code
                            if res.status_code == 429:
                                record["error"] = "rate_limited"
                                delay = res.headers.get("Retry-After", "1")
                                if attempt == 2 or not delay.isdecimal() or int(delay) > 30:
                                    break
                                self.next[name] = time.monotonic()+max(int(delay), 2**attempt)+random.random()
                                continue
                            if not res.is_success:
                                record["error"] = "http_error"
                                break
                            raw = bytearray()
                            for chunk in res.iter_bytes(16384):
                                if len(raw)+len(chunk) > 1_000_000:
                                    raise ValueError("oversize")
                                raw.extend(chunk)
                            record.update(data=normalize(name, raw, retrieval_url or TARGET), error=None)
                            if operation == "model":
                                meta = json.loads(raw)
                                record["usage"] = meta.get("usage") or meta.get("usageMetadata")
                    except httpx.TimeoutException:
                        record["error"] = "timeout"
                    except httpx.HTTPError:
                        record["error"] = "transport"
                    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
                        record["error"] = "schema"
                    break
                self.failures[name] = self.failures[name]+1 if record["error"] else 0
        record["ms"] = round((time.monotonic()-start)*1000, 3)
        return record


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("names", nargs="+", choices=[name for name, (operation, _) in ENDPOINTS.items() if operation != "model"])
    p.add_argument("--attempts", required=True, type=int)
    a = p.parse_args()
    if not 1 <= a.attempts <= 20:
        p.error("choose 1 to 20 requests")
    for record in Gateway(attempts=a.attempts).batch(a.names):
        # Never log retrieved text, signed URLs or original request headers.
        data = record.pop("data")
        print(json.dumps(dict(record, response_hash=digest(data) if data else None,
                              probe=probe_score(record["operation"], data))))
