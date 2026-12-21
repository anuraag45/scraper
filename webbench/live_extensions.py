"""Owner-scoped, append-only reviews and expiring summary capability links."""
import hashlib
import json
import os
import secrets
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from . import live_access, live_db, live_lab

router = APIRouter(prefix="/api/v1/live")


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    base_revision: int = Field(ge=0)
    verdict: Literal["pass", "fail", "abstain"]
    rationale: str = Field(min_length=1, max_length=800)


def owner(conn, run, principal):
    row = conn.execute("SELECT * FROM live_runs WHERE id=? AND principal=?", (run, principal)).fetchone()
    if not row:
        raise HTTPException(404, "not found")
    return row


def review_history(conn, run, job):
    return [dict(row) for row in conn.execute("SELECT * FROM live_reviews WHERE run=? AND job=? ORDER BY revision", (run, job))]


@router.get("/runs/{run}/reviews/{job}")
def reviews(run: str, job: int, principal: str = Depends(live_access.access)):
    with live_db.transaction() as conn:
        owner(conn, run, principal)
        return review_history(conn, run, job)


@router.post("/runs/{run}/reviews/{job}", status_code=201)
def add_review(run: str, job: int, review: Review, principal: str = Depends(live_access.access)):
    with live_db.transaction() as conn:
        owner(conn, run, principal)
        evidence = conn.execute("SELECT state,result FROM live_jobs WHERE run=? AND n=?", (run, job)).fetchone()
        if not evidence or evidence["state"] != "done" or not evidence["result"]:
            raise HTTPException(409, "review a successful completed request")
        history = review_history(conn, run, job)
        revision = history[-1]["revision"] if history else 0
        if revision != review.base_revision:
            raise HTTPException(409, "review changed; refresh before revising")
        if not review.rationale.strip() or revision >= 20:
            raise HTTPException(422, "provide a rationale; maximum twenty revisions")
        conn.execute("INSERT INTO live_reviews VALUES(?,?,?,?,?,?,?)",
                     (run, job, revision+1, review.verdict, review.rationale.strip(),
                      hashlib.sha256(evidence["result"].encode()).hexdigest(), time.time()))
        return review_history(conn, run, job)[-1]


@router.get("/runs/{run}/calibration")
def calibration(run: str, principal: str = Depends(live_access.access)):
    with live_db.transaction() as conn:
        owner(conn, run, principal)
        pairs = []
        for job in conn.execute("SELECT n,result FROM live_jobs WHERE run=? AND state='done'", (run,)):
            history = review_history(conn, run, job["n"])
            if not history:
                continue
            coverage = json.loads(job["result"]).get("literal_coverage")
            verdict = history[-1]["verdict"]
            pairs.append(dict(job=job["n"], revision=history[-1]["revision"], human=verdict,
                              baseline=None if coverage is None else "pass" if coverage == 1 else "fail"))
        usable = [pair for pair in pairs if pair["baseline"] and pair["human"] != "abstain"]
        return dict(pairs=pairs, decisions=len(usable), agreement=sum(p["human"] == p["baseline"] for p in usable)/len(usable) if usable else None,
                    methodology="Latest human revision versus complete literal-coverage baseline; descriptive agreement, no model judge.")


class ShareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    hours: int = Field(default=24, ge=1, le=24)
    consent: Literal[True]


@router.post("/runs/{run}/shares", status_code=201)
def share(run: str, choice: ShareRequest, principal: str = Depends(live_access.access)):
    report = live_lab.report(run, principal, include_text=False)
    if report["state"] != "completed":
        raise HTTPException(409, "share a completed report")
    # Exclude private objective, query strings, expected answers, evidence and review notes.
    snapshot = {key: report[key] for key in ("summary", "started", "ended", "recommendation", "limitations", "mode")}
    snapshot["summary"] = [{key: value for key, value in row.items() if key != "per_url"} for row in report["summary"]]
    token = secrets.token_urlsafe(32)
    share_id = secrets.token_hex(16)
    expires = time.time() + choice.hours * 3600
    with live_db.transaction() as conn:
        owner(conn, run, principal)
        conn.execute("DELETE FROM live_shares WHERE expires<=?", (time.time(),))
        if live_db.scalar(conn, "SELECT count(*) AS n FROM live_shares WHERE run=?", (run,)) >= 3:
            raise HTTPException(429, "maximum three active links per run")
        conn.execute("INSERT INTO live_shares VALUES(?,?,?,?,?)", (share_id, run, hashlib.sha256(token.encode()).hexdigest(), json.dumps(snapshot), expires))
    return dict(id=share_id, path="/share.html#"+token, expires=expires)


@router.get("/runs/{run}/shares")
def shares(run: str, principal: str = Depends(live_access.access)):
    with live_db.transaction() as conn:
        owner(conn, run, principal)
        return [dict(row) for row in conn.execute("SELECT id,expires FROM live_shares WHERE run=? AND expires>?", (run, time.time()))]


@router.post("/runs/{run}/shares/{share_id}/revoke")
def revoke(run: str, share_id: str, principal: str = Depends(live_access.access)):
    with live_db.transaction() as conn:
        owner(conn, run, principal)
        conn.execute("DELETE FROM live_shares WHERE id=? AND run=?", (share_id, run))
    return {"revoked": True}


@router.get("/shared")
def shared(request: Request):
    authorization = request.headers.get("authorization", "")
    token = authorization.removeprefix("Share ")
    if not authorization.startswith("Share ") or len(token) != 43:
        raise HTTPException(404, "link expired or invalid")
    with live_db.transaction() as conn:
        row = conn.execute("SELECT snapshot,expires FROM live_shares WHERE token_hash=? AND expires>?",
                           (hashlib.sha256(token.encode()).hexdigest(), time.time())).fetchone()
        if not row:
            raise HTTPException(404, "link expired or invalid")
        return {**json.loads(row["snapshot"]), "expires": row["expires"]}


@router.get("/schedule")
def schedule_status(principal: str = Depends(live_access.access)):
    with live_db.transaction() as conn:
        row = conn.execute("SELECT next_due,expires,last_run,last_status FROM live_schedules WHERE principal=? AND expires>?", (principal, time.time())).fetchone()
        return dict(row) if row else None


@router.post("/runs/{run}/schedule", status_code=201)
def create_schedule(run: str, request: Request, principal: str = Depends(live_access.access)):
    if not live_access.public_mode():
        raise HTTPException(404, "public workspace only")
    token = request.headers.get("authorization", "").removeprefix("Bearer ") or request.cookies.get(live_access.COOKIE, "")
    if live_access.verify(token) != principal:
        raise HTTPException(401, "workspace token required")
    expiry = int(token.split(".")[1])
    due = time.time() + 86400
    if expiry <= due:
        raise HTTPException(409, "workspace expires before the next daily run")
    with live_db.transaction() as conn:
        row = owner(conn, run, principal)
        if row["state"] != "completed":
            raise HTTPException(409, "schedule a completed run")
        live_lab.LiveConfig.model_validate(json.loads(row["config"]))
        conn.execute("DELETE FROM live_schedules WHERE expires<=?", (time.time(),))
        if not conn.execute("SELECT 1 FROM live_schedules WHERE principal=?", (principal,)).fetchone() and live_db.scalar(conn, "SELECT count(*) AS n FROM live_schedules") >= 8:
            raise HTTPException(429, "all schedule slots are in use")
        conn.execute("DELETE FROM live_schedules WHERE principal=?", (principal,))
        conn.execute("INSERT INTO live_schedules VALUES(?,?,?,?,?,NULL,NULL)", (principal, row["config"], live_access.source_id(request), due, expiry))
    live_lab.wake.set()
    return schedule_status(principal)


@router.post("/schedule/cancel")
def cancel_schedule(principal: str = Depends(live_access.access)):
    with live_db.transaction() as conn:
        conn.execute("DELETE FROM live_schedules WHERE principal=?", (principal,))
    return {"cancelled": True}


def dispatch_due():
    if not live_access.public_mode() or not live_lab.enabled():
        return 0
    now = time.time()
    with live_db.transaction() as conn:
        principals = [row["principal"] for row in conn.execute("SELECT principal FROM live_schedules WHERE next_due<=? AND expires>?", (now, now))]
    count = 0
    for principal in principals:
        try:
            with live_db.transaction() as conn:
                row = conn.execute("SELECT * FROM live_schedules WHERE principal=? AND next_due<=? AND expires>?", (principal, now, now)).fetchone()
                if not row:
                    continue
                config = live_lab.LiveConfig.model_validate(json.loads(row["config"])).model_dump()
                run = live_lab.enqueue_locked(conn, config, "schedule:" + str(row["next_due"]), principal, row["source"])
                conn.execute("UPDATE live_schedules SET next_due=?,last_run=?,last_status='queued' WHERE principal=?", (now+86400, run, principal))
                count += 1
        except (HTTPException, ValueError):
            with live_db.transaction() as conn:
                conn.execute("UPDATE live_schedules SET next_due=?,last_status='skipped' WHERE principal=? AND next_due<=?", (now+86400, principal, now))
    if count:
        live_lab.wake.set()
    return count


@router.post("/scheduler/tick")
def scheduler_tick(request: Request):
    key = os.getenv("WEBBENCH_SCHEDULER_SECRET", "")
    if len(key) < 32 or not secrets.compare_digest(request.headers.get("authorization", ""), "Bearer "+key):
        raise HTTPException(401, "scheduler credentials required")
    return {"queued": dispatch_due()}
