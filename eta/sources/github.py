"""GitHub: checks on a PR's head commit, or the jobs of one Actions run.

History identity: an Actions job is "the same thing" as the job with the same name in the
same workflow (by workflow ID, so renaming the workflow file keeps history). A PR check
resolves through its details_url: an Actions job gets its workflow's history, a Pulumi
Deployments check gets that stack's, anything else none.
"""

import json
import re
import statistics
import subprocess
from concurrent.futures import ThreadPoolExecutor
from functools import partial

from .. import core
from ..core import SAMPLES, ApiError, Item, cache_file, cached, fmt, opt_ts, ts, with_pending
from . import pulumi

USAGE = """\
  owner/repo#N, gh:owner/repo#N   checks on a PR's head commit
  owner/repo/runs/ID              jobs of one Actions run
                                  (github.com PR and run URLs work too)"""

REPO = r"(?:gh:|https://github\.com/)?([\w.-]+/[\w.-]+)"
OK = ("success", "skipped", "neutral")


def match(t):
    if m := re.fullmatch(REPO + r"(?:#|/pull/)(\d+)(?:/.*)?", t):
        return "pr", m[1], m[2]
    if m := re.fullmatch(REPO + r"/(?:actions/)?runs/(\d+)(?:/.*)?", t):
        return "run", m[1], m[2]
    return None


def items(ref, opts):
    kind, repo, n = ref
    return (pr_items if kind == "pr" else run_items)(repo, n, opts)


# ---- API ----

def gh(path):
    p = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    if p.returncode:
        raise ApiError(f"gh api {path}: {p.stderr.strip() or p.stdout.strip()}")
    return json.loads(p.stdout)


def run_info(repo, run_id):
    """A run's workflow_id, name (its workflow's) and run_number never change: cached without
    TTL in one map file."""
    f = cache_file("gh-runs")
    m = json.loads(f.read_text()) if f.exists() else {}
    k = f"{repo}/{run_id}"
    if k not in m:
        r = gh(f"repos/{repo}/actions/runs/{run_id}")
        m[k] = {"workflow_id": r["workflow_id"], "name": r["name"], "run_number": r["run_number"]}
        core.CACHE.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(m))
    return m[k]


def history(repo, workflow_id):
    """{job name: {"total": [durations], "failed": [durations], "queue": [waits for a runner],
    "steps": {name: [durations]}}}
    from the workflow's last SAMPLES successful runs. "failed" holds the jobs that failed
    inside those runs (continue-on-error, advisory jobs); steps only from successful jobs."""
    def fetch():
        runs = gh(f"repos/{repo}/actions/workflows/{workflow_id}/runs"
                  f"?status=success&per_page={SAMPLES}")["workflow_runs"]
        with ThreadPoolExecutor(8) as ex:
            job_lists = list(ex.map(
                lambda r: gh(f"repos/{repo}/actions/runs/{r['id']}/jobs?per_page=100")["jobs"], runs))
        out = {}
        for jobs in job_lists:
            for j in jobs:
                if j["conclusion"] not in ("success", "failure") or not (j["started_at"] and j["completed_at"]):
                    continue
                rec = out.setdefault(j["name"], {"total": [], "failed": [], "queue": [], "steps": {}})
                took = ts(j["completed_at"]) - ts(j["started_at"])
                if j["conclusion"] == "failure":
                    rec["failed"].append(took)
                    continue
                rec["total"].append(took)
                if j.get("created_at"):
                    rec["queue"].append(max(ts(j["started_at"]) - ts(j["created_at"]), 0))
                for s in j.get("steps") or []:
                    if s["conclusion"] == "success" and s.get("started_at") and s.get("completed_at"):
                        rec["steps"].setdefault(s["name"], []).append(
                            ts(s["completed_at"]) - ts(s["started_at"]))
        return out
    return cached(f"gh-{repo}-wf{workflow_id}-steps", fetch)


def samples(rec):
    """(durations, basis) for a job: its successful runs; else its failed ones, named in the
    basis (an advisory job that always fails still has a usual length); else none."""
    if rec.get("total"):
        return rec["total"], None
    if failed := rec.get("failed"):
        return failed, f"median {fmt(statistics.median(failed))} of failed runs, n={len(failed)}"
    return [], None


# ---- items ----

def state(status):
    return {"completed": "done", "in_progress": "running", "waiting": "waiting"}.get(status, "queued")


def item(o, samples=(), basis=None):
    """Item from a check run, job or step: they share status/conclusion/started_at/completed_at.
    A conclusion with the status still open is done: GitHub never finalized it. The url of an
    Actions job is its run's page, where a deployment waiting for approval is reviewed."""
    st, result = state(o["status"]), o.get("conclusion") or o["status"]
    if st != "done" and o.get("conclusion"):
        st, result = "done", f"{o['conclusion']} (GitHub hasn't finalized)"
    url = o.get("details_url") or o.get("html_url")
    return Item(o["name"], st, opt_ts(o, "started_at"), opt_ts(o, "completed_at"),
                result=result, ok=o.get("conclusion") in OK, samples=list(samples), basis=basis,
                note="waiting for approval" if st == "waiting" else None,
                url=re.sub(r"(/actions/runs/\d+)/job/\d+.*", r"\1", url) if url else None)


def unstick(it, job, rec):
    """A stuck job (core.stuck): its first unfinished step as a child row, so the row says
    where it hangs; or, when every step has finished, the job as done, since only GitHub's
    status for it is still open."""
    steps = job.get("steps") or []
    if steps and all(s["status"] == "completed" for s in steps):
        it.state, it.ok = "done", all(s.get("conclusion") in OK for s in steps)
        it.result = f"{'success' if it.ok else 'failure'} (GitHub hasn't finalized)"
        it.finished = max((t for s in steps if (t := opt_ts(s, "completed_at"))), default=None)
    elif cur := next((s for s in steps if s["status"] != "completed"), None):
        it.children = [item(cur, rec.get("steps", {}).get(cur["name"], []))]


def job_steps(j, rec):
    hist = rec.get("steps", {})
    return with_pending([item(s, hist.get(s["name"], [])) for s in j.get("steps") or []],
                        hist, j["status"] != "completed")


def check_steps(repo, run_id, job_id, name):
    return job_steps(gh(f"repos/{repo}/actions/jobs/{job_id}"),
                     history(repo, run_info(repo, run_id)["workflow_id"]).get(name, {}))


def queue(it, o, rec):
    """Mark a queued Actions job with when it entered the queue (a job's created_at, a check
    run's started_at) and its usual wait for a runner, so core.stuck can tell a runner that
    never comes. Only Actions jobs: a Pulumi deployment queue can rightly wait for hours."""
    if it.state == "queued":
        it.queued = opt_ts(o, "created_at") or opt_ts(o, "started_at")
        it.queue_samples = list(rec.get("queue", []))


def check_samples(repo, c):
    """(durations, basis) for a check run, through its details_url."""
    url = c.get("details_url") or ""
    if m := re.search(r"/actions/runs/(\d+)/job/", url):
        return samples(history(repo, run_info(repo, m[1])["workflow_id"]).get(c["name"], {}))
    if m := re.match(r"https://app\.pulumi\.com/([^/]+/[^/]+/[^/]+)/", url):
        # Pulumi's GitHub app posts "<stack> - <op> deployment" for the whole
        # deployment and "<stack> - Update (<op>)" for its `pulumi <op>` step.
        hist = pulumi.history(m[1])
        if s := re.search(r"Update \((\w+)\)$", c["name"]):
            return hist.get(s[1], {}).get("steps", {}).get(f"pulumi {s[1]}", []), None
        if s := re.search(r"(\w+) deployment$", c["name"]):
            return hist.get(s[1], {}).get("total", []), None
    return [], None


def latest_checks(runs):
    """One check run per check: the newest (highest id) per name and app, as GitHub's own
    rollup does. A rerun (a re-triggered title lint, say) replaces the run it reran."""
    latest = {}
    for c in runs:
        key = (c["name"], (c.get("app") or {}).get("id"))
        if key not in latest or c["id"] > latest[key]["id"]:
            latest[key] = c
    return sorted(latest.values(), key=lambda c: c["name"])


def pr_items(repo, number, opts):
    sha = gh(f"repos/{repo}/pulls/{number}")["head"]["sha"]
    out = []
    for c in latest_checks(gh(f"repos/{repo}/commits/{sha}/check-runs?per_page=100")["check_runs"]):
        # History only for rows that print: in flight, failed, or everything with --all.
        shown = opts.all or c["status"] != "completed" or c.get("conclusion") not in OK
        it = item(c, *(check_samples(repo, c) if shown else ((), None)))
        if m := re.search(r"/actions/runs/(\d+)/job/(\d+)", c.get("details_url") or ""):
            it.expand = partial(check_steps, repo, m[1], m[2], c["name"])
            rec = history(repo, run_info(repo, m[1])["workflow_id"]).get(c["name"], {}) if shown else {}
            queue(it, c, rec)
            if it.state == "running" and core.stuck(it):
                unstick(it, gh(f"repos/{repo}/actions/jobs/{m[2]}"), rec)
        out.append(it)
    return f"{repo}#{number}", out


def run_items(repo, run_id, opts):
    """The run's jobs, labeled `owner/repo › <workflow> #<run number>` as GitHub shows the run."""
    run = run_info(repo, run_id)
    label = f"{repo} › {run['name']} #{run['run_number']}"
    jobs = gh(f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100")["jobs"]
    if not opts.all and all(j["status"] == "completed" for j in jobs):
        return label, [item(j) for j in jobs]
    hist = history(repo, run["workflow_id"])
    out = []
    for j in jobs:
        rec = hist.get(j["name"], {})
        it = item(j, *samples(rec))
        it.expand = partial(job_steps, j, rec)
        queue(it, j, rec)
        if it.state == "running" and core.stuck(it):
            unstick(it, j, rec)
        out.append(it)
    return label, out
