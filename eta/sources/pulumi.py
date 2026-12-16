"""Pulumi Deployments of one stack, or one deployment of it.

History identity: same stack, same operation (update, preview, destroy, ...); steps by name.
A single queued deployment also gets the queue ahead of it: Pulumi runs a stack's
deployments one at a time, oldest first.
Needs a token in ~/.pulumi/credentials.json. It goes to curl on stdin, never argv.
"""

import json
import re
import statistics
import subprocess
import time
from functools import partial
from pathlib import Path

from ..core import SAMPLES, ApiError, Item, cached, fmt, opt_ts, ts, with_pending

USAGE = """\
  org/project/stack, pulumi:...   Pulumi Deployments of a stack (app.pulumi.com URLs too)
  org/project/stack#N             one deployment, with the queue ahead of it"""

API = "https://api.pulumi.com/api/"
QUEUED = {"not-started", "accepted", "queued", "pending"}
DONE = {"succeeded", "failed", "skipped"}


def match(t):
    """(stack, deployment version or None)."""
    m = re.fullmatch(r"(?:pulumi:|https://app\.pulumi\.com/)?([\w.-]+/[\w.-]+/[\w.-]+)"
                     r"(?:#(\d+)|/deployments/(\d+)/?|/.*)?", t)
    return m and (m[1], int(v) if (v := m[2] or m[3]) else None)


# ---- API ----

_token = None


def pulumi(path):
    global _token
    if _token is None:
        creds = json.loads((Path.home() / ".pulumi/credentials.json").read_text())
        _token = creds["accessTokens"]["https://api.pulumi.com"]
    p = subprocess.run(
        ["curl", "-sS", "--fail-with-body", "-H", "@-",
         "-H", "Accept: application/vnd.pulumi+8", API + path],
        input=f"Authorization: token {_token}\n", capture_output=True, text=True)
    if p.returncode:
        raise ApiError(f"pulumi {path}: {p.stderr.strip()} {p.stdout.strip()[:200]}")
    return json.loads(p.stdout)


def job(d):
    jobs = d.get("jobs") or []
    return jobs[0] if jobs else None


def history(stack):
    """{op: {"total": [durations], "steps": {name: [durations]}}} from succeeded deployments."""
    def fetch():
        out = {}
        for page in (1, 2, 3):
            ds = pulumi(f"stacks/{stack}/deployments?pageSize=100&page={page}")["deployments"]
            for d in ds:
                j = job(d)
                if d["status"] != "succeeded" or not j or not j.get("started"):
                    continue
                rec = out.setdefault(d["pulumiOperation"], {"total": [], "steps": {}})
                if len(rec["total"]) >= SAMPLES:
                    continue
                rec["total"].append(ts(j["lastUpdated"]) - ts(j["started"]))
                for s in j.get("steps") or []:
                    if s.get("started") and s.get("lastUpdated"):
                        rec["steps"].setdefault(s["name"], []).append(
                            ts(s["lastUpdated"]) - ts(s["started"]))
            if len(ds) < 100 or all(len(r["total"]) >= SAMPLES for r in out.values()):
                break
        return out
    return cached(f"pulumi-{stack}", fetch)


# ---- items ----

def state(status):
    return "queued" if status in QUEUED else "done" if status in DONE else "running"


def item(name, o, samples):
    """Item from a deployment's job or one of its steps."""
    return Item(name, state(o["status"]), opt_ts(o, "started"), opt_ts(o, "lastUpdated"),
                result=o["status"], ok=o["status"] in ("succeeded", "skipped"), samples=samples)


def steps(j, rec, live):
    hist = rec.get("steps", {})
    return with_pending([item(s["name"], s, hist.get(s["name"], [])) for s in j.get("steps") or []],
                        hist, live)


def row(stack, d, hist):
    """A deployment's row: its current step as a child while it runs, every step with --steps."""
    op = d["pulumiOperation"]
    rec = hist.get(op, {})
    j = job(d) or {}
    it = item(f"{stack} #{d['version']} {op}", {**j, "status": d["status"]}, rec.get("total", []))
    if d.get("paused") and not j.get("started"):
        it.state, it.note = "paused", "paused (stack deployment queue paused)"
    live = d["status"] not in DONE
    it.expand = partial(steps, j, rec, live)
    if live and (s := next((s for s in j.get("steps") or [] if s["status"] == "running"), None)):
        it.children = [item(s["name"], s, rec.get("steps", {}).get(s["name"], []))]
    return it


def queue_wait(ahead, hist):
    """Seconds until the deployments ahead finish: the running one's median minus its
    elapsed (not below 0), plus each queued one's median. None if an operation has no history."""
    wait = 0.0
    for d in ahead:
        samples = hist.get(d["pulumiOperation"], {}).get("total")
        if not samples:
            return None
        started = opt_ts(job(d) or {}, "started")
        wait += max(statistics.median(samples) - (time.time() - started if started else 0), 0)
    return wait


def one(stack, version):
    ds = pulumi(f"stacks/{stack}/deployments?pageSize=100&page=1")["deployments"]
    d = next((d for d in ds if d["version"] == version), None)
    if d is None:
        raise ApiError(f"{stack}: deployment #{version} is not among its last 100")
    hist = history(stack)
    it = row(stack, d, hist)
    if it.state == "queued":
        ahead = [a for a in ds if a["version"] < version and a["status"] not in DONE]
        wait = it.wait = queue_wait(ahead, hist)
        it.note = f"{len(ahead)} ahead" if ahead else "next"
        if wait is not None:
            it.note += f", starts in ~{fmt(wait)}"
            if it.samples:
                it.note += f", done in ~{fmt(wait + statistics.median(it.samples))}"
    return f"{stack} #{version}", [it]


def items(ref, opts):
    stack, version = ref
    if version is not None:
        return one(stack, version)
    ds = pulumi(f"stacks/{stack}/deployments?pageSize={5 if opts.all else 20}&page=1")["deployments"]
    hist = history(stack) if opts.all or any(d["status"] not in DONE for d in ds) else {}
    out = [row(stack, d, hist) for d in ds]
    for it in out:
        it.history = it.state == "done"  # the stack's past deployments, listed for context
    return stack, out
