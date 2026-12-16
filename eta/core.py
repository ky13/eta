"""The source-independent part of eta: the item model, the estimate, the renderer,
and helpers sources share (timestamps, the cache, JSON over HTTP)."""

import json
import os
import re
import statistics
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

SAMPLES = 20
TTL = 3600
CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "eta"  # refetchable copies
STATE = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")) / "eta"  # kept nowhere else
refresh = False


class ApiError(Exception):
    pass


@dataclass
class Opts:
    all: bool = False    # --all: finished items too
    steps: bool = False  # --steps: every item's full child list


@dataclass
class Item:
    """One thing in flight, as a source reports it.

    state: queued | running | waiting | paused | done (the source maps its own vocabulary).
    The expected total is `expected` when the source knows it, else the median of `samples`
    (past durations of the same thing). With `progress` (0..1, measured by the source) the
    bar shows that progress and time left is expected x (1 - progress), or the pace so far
    when there is no expected total. Without it the bar is elapsed / expected.
    """
    name: str
    state: str
    started: float | None = None      # epoch seconds
    finished: float | None = None
    result: str | None = None         # done: the word shown, e.g. "success", "cancelled"
    ok: bool = True                   # done: green or red
    samples: list[float] = field(default_factory=list)
    expected: float | None = None
    basis: str | None = None          # replaces "median 17m, n=3" in the text
    progress: float | None = None
    elapsed: float | None = None      # replaces now - started, e.g. print time without pauses
    note: str | None = None           # waiting/paused text; on a queued row, after "queued, "
    children: list["Item"] = field(default_factory=list)
    expand: Callable[[], list["Item"]] | None = None  # full child list, called only with --steps
    history: bool = False             # done and listed only for context (a stack's past runs):
                                      # its result isn't current, so it's shown only with --all
    queued: float | None = None       # epoch seconds it entered a queue it can hang in (a CI
                                      # job waiting for a runner); set only where that's a fault
    queue_samples: list[float] = field(default_factory=list)  # past waits in that queue
    wait: float | None = None         # seconds until it's expected to start (the queue ahead)
    url: str | None = None            # the page to act on it: shown under a waiting row
                                      # (where GitHub asks for a deployment's approval)


# ---- time ----

def ts(s):
    """Epoch seconds from ISO timestamps (also nanosecond fractions and naive UTC)."""
    s = re.sub(r"(\.\d{6})\d+", r"\1", s.replace(" ", "T").replace("Z", "+00:00"))
    d = datetime.fromisoformat(s)
    return (d if d.tzinfo else d.replace(tzinfo=UTC)).timestamp()


def opt_ts(o, key):
    return ts(o[key]) if o.get(key) else None


def fmt(sec):
    sec = round(sec)
    if sec < 60:
        return f"{sec}s"
    m = round(sec / 60)
    return f"{m}m" if m < 60 else f"{m // 60}h{m % 60:02d}m"


# ---- cache + HTTP ----

def cache_file(key):
    return CACHE / (re.sub(r"[^\w.-]", "_", key) + ".json")


def save_json(path, data):
    """data as JSON at path, written to a temp file first and renamed into place, so a
    reader never sees half a file. eta and an eta pane's eta often run at the same time."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(path)


def cached(key, fetch):
    """fetch() at most once per TTL per key: one JSON file per key, written atomically."""
    f = cache_file(key)
    if not refresh and f.exists() and time.time() - f.stat().st_mtime < TTL:
        return json.loads(f.read_text())
    data = fetch()
    save_json(f, data)
    return data


def http_json(url, headers=None, timeout=10):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}),
                                    timeout=timeout) as r:
            return json.load(r)
    except (urllib.error.URLError, TimeoutError) as e:
        raise ApiError(f"{url}: {e}") from None


# ---- estimate ----

def with_pending(children, hist, live):
    """While the parent is live, children its history knows but the source hasn't listed
    yet show as queued, so the whole remaining shape is visible."""
    if live:
        listed = {c.name for c in children}
        children = children + [Item(n, "queued", samples=s) for n, s in hist.items() if n not in listed]
    return children


# Running past both 3x the expected total and 10 minutes over it: likely waiting on
# something that won't come (a runner, an approval), not just slow. A queued item with a
# `queued` time gets the same test against its usual wait, or QUEUE_STUCK with no history.
STUCK_RATIO = 3
STUCK_MIN = 600
QUEUE_STUCK = 1800


def short(left):
    return "<1m" if left < 60 else fmt(left)


def left_text(left):
    return f"{'' if left < 60 else '~'}{short(left)} left"


def expected(it):
    """The expected total: the source's own, else the median of the samples, else None."""
    return it.expected if it.expected is not None else (
        statistics.median(it.samples) if it.samples else None)


def not_started(it):
    return it.state == "queued" or (it.state == "running" and not it.started and it.elapsed is None)


def elapsed(it):
    return it.elapsed if it.elapsed is not None else time.time() - it.started


def usual_wait(it):
    return statistics.median(it.queue_samples) if it.queue_samples else None


def stuck(it):
    if it.state == "queued" and it.queued is not None:
        wait, usual = time.time() - it.queued, usual_wait(it)
        if usual is None:
            return wait > QUEUE_STUCK
        return wait > STUCK_RATIO * usual and wait - usual > STUCK_MIN
    total = expected(it)
    if it.state != "running" or not_started(it) or it.progress is not None or not total:
        return False
    e = elapsed(it)
    return e > STUCK_RATIO * total and e - total > STUCK_MIN


def remaining(it):
    """Seconds left (0 once past the expected total), or None when unknown or not in flight."""
    total = expected(it)
    if not_started(it):
        return None if total is None else total + (it.wait or 0)
    if it.state != "running":
        return None
    if it.progress is not None:
        p = it.progress
        if total is not None:
            return total * (1 - p)
        return elapsed(it) * (1 - p) / p if p > 0 else None
    return max(total - elapsed(it), 0) if total is not None else None


class Row(NamedTuple):
    """One line of output: `pct` then `text`, the plain sentence. A terminal gets numbers in
    columns instead: `pct`, `when` (a time and what it is: left, over, took, wait), `dur` (elapsed,
    expected total), then `counts` (a header's (tone, n) tally) and `extra`, a word or two."""
    pad: str            # tree drawing before the name
    name: str
    frac: float | None  # share done
    tone: str           # run | over | stuck | waiting | paused | idle | ok | fail
    text: str
    pct: str = ""
    when: tuple = ("", "")
    dur: tuple = ("", "")
    extra: str = ""
    counts: tuple = ()


def percent(frac):
    return f"{round(frac * 100)}%"


def about(sec):
    """An expected duration, marked as the estimate it is."""
    return f"~{fmt(sec)}"


def describe(it, pad=""):
    """The item's Row."""
    def row(frac, tone, text, when=("", ""), dur=("", ""), extra="", live=True):
        return Row(pad, it.name, frac, tone, text, percent(frac) if live and frac is not None else "",
                   when, dur, extra or it.basis or "")

    total = expected(it)
    want = about(total) if total is not None else ""
    hist = it.basis or (f"median {fmt(total)}, n={len(it.samples)}" if it.samples else "no history")
    if it.state in ("waiting", "paused"):
        note = it.note or it.state
        # elapsed only from a source's own clock: time since `started` here is mostly the wait
        return row(it.progress, it.state, note, dur=(fmt(it.elapsed) if it.elapsed is not None else "", want),
                   extra=note)
    if not_started(it):
        if stuck(it):
            waited, usual = fmt(time.time() - it.queued), usual_wait(it)
            return row(None, "stuck", f"stuck? queued {waited} "
                       f"({'usually ' + fmt(usual) if usual is not None else 'no queue history'})",
                       (waited, "wait"), ("", about(usual) if usual is not None else "?"))
        queued = f"queued, {it.note}" if it.note else "queued"
        left = remaining(it)
        return row(None, "idle", f"{queued} ({hist})" if total is not None else queued,
                   (short(left), "left") if left is not None else ("", ""), ("", want), it.note or "")
    if it.state == "done":
        took = fmt(it.finished - it.started) if it.started and it.finished else ""
        result = it.result or "done"
        return row(1.0, "ok" if it.ok else "fail", f"{result}{' in ' + took if took else ''} ({hist})",
                   (took, "took") if took else ("", ""), ("", want), "" if it.ok else result, live=False)
    e = elapsed(it)
    gone = fmt(e)
    if it.progress is not None:
        p = it.progress
        if total is not None:
            left = total * (1 - p)
            return row(p, "run", f"{left_text(left)} ({hist})", (short(left), "left"), (gone, want))
        if p > 0:
            left = e * (1 - p) / p
            return row(p, "run", f"{left_text(left)} ({it.basis or 'from pace'})", (short(left), "left"),
                       (gone, about(e / p)), "from pace")
        return row(0.0, "run", f"running {gone} ({hist})", ("?", "left"), (gone, "?"))
    if total is None:
        return row(None, "run", f"running {gone} ({hist})", ("?", "left"), (gone, "?"))
    left = total - e
    if stuck(it):
        return row(e / total, "stuck", f"stuck? over median by {fmt(-left)} ({hist})", (fmt(-left), "over"), (gone, want))
    if left < 0:
        return row(e / total, "over", f"over median by {fmt(-left)} ({hist})", (fmt(-left), "over"), (gone, want))
    return row(e / total, "run", f"{left_text(left)} ({hist})", (short(left), "left"), (gone, want))


class Link(NamedTuple):
    """A line under a waiting row: the page to act on it, e.g. to approve a deployment."""
    pad: str
    url: str
    tone: str = "waiting"


class Note(NamedTuple):
    """A line of plain text in a panel, dim: what a target says when nothing is in flight."""
    text: str
    tone: str = "idle"


class Section(NamedTuple):
    """One target in a panel: its label and header row (state glyph, counts) in the edge
    above it, its rows inside. `head` is None for a target that failed to load."""
    label: str
    head: Row | None
    rows: list


def crumb(label, name):
    """A row's name with its target's label in front, unless the name already starts with it."""
    return name if name.startswith(label) else f"{label} › {name}"


def rows(items, steps, pad=None):
    """Rows for items and, as a tree under each, its children (full list with --steps). A
    waiting item with a `url` gets it on a Link line under its row."""
    out = []
    for i, it in enumerate(items):
        last = i == len(items) - 1
        out.append(describe(it, "" if pad is None else f"{pad}{'└' if last else '├'} "))
        kids = it.expand() if steps and it.expand else it.children
        under = "  " if pad is None else pad + ("  " if last else "│ ")
        if it.state == "waiting" and it.url:
            out.append(Link(under + ("│ " if kids else "" if pad is None else "  "), it.url))
        if kids:
            out += rows(kids, steps, under)
    return out


# ---- output ----

BAR = 20
EIGHTHS = "▏▎▍▌▋▊▉"
GLYPH = {"run": "●", "over": "●", "stuck": "⚠", "waiting": "!", "paused": "⏸", "idle": "○", "ok": "✓", "fail": "✗"}
SGR = {"run": "36", "over": "33", "stuck": "35", "waiting": "1;33", "paused": "33", "idle": "", "ok": "32",
       "fail": "31"}
ALERT = ("fail", "stuck", "waiting", "paused")  # tones that want a look, worst first
PCT = 5   # the percent column: "1200%"
WHEN = 6  # a time: "1h05m"
EDGE, TITLE = "38;2;1;120;212", "1;38;2;255;166;43"  # panel borders and titles: Textual's default primary and accent
STYLE = re.compile(r"\033\[[\d;]*m")


def tone(row):
    return "fail" if isinstance(row, str) else row.tone


def tones(sections):
    """The tone of each line `panel` draws: an edge takes its section's state."""
    out = []
    for s in sections:
        out += ["fail" if s.head is None else s.head.tone] + [tone(r) for r in s.rows]
    return out + ["idle"]


def cells(frac, n):
    """(done, rest) of an n-cell block bar, an eighth of a cell at a time; rest is the shaded track."""
    if frac is None:
        return "", "░" * n
    filled = min(frac, 1.0) * n
    full, part = int(filled), int((filled - int(filled)) * 8)
    done = "█" * full + (EIGHTHS[part - 1] if part and full < n else "")
    return done, "░" * (n - len(done))


def bar(frac):
    return "".join(cells(frac, BAR))


def render(rows):
    """Rows as aligned plain lines: name, bar, percent, text. A str row passes through as is."""
    width = max((len(r.pad + r.name) for r in rows if isinstance(r, Row)), default=0)
    for r in rows:
        if isinstance(r, str):
            yield r
            continue
        if isinstance(r, Link):
            yield r.pad + r.url
            continue
        yield f"{r.pad + r.name:<{width}}  ▕{bar(r.frac)}▏ {r.pct:>4}  {r.text}"


def sgr(color, code, s):
    return f"\033[{code}m{s}\033[0m" if color and code and s else s


def cut(s, n):
    """s in at most n cells, ending in … when cut."""
    return s if len(s) <= n else s[:n - 1] + "…" if n > 0 else ""


def width(s):
    """Cells s takes on screen: its length without color codes."""
    return len(STYLE.sub("", s))


def clip(s, n):
    """A painted line in at most n cells, ending in … when cut; its color codes are kept and
    closed."""
    if width(s) <= n:
        return s
    out, k = [], 0
    for tok in re.split(f"({STYLE.pattern})", s):
        if STYLE.fullmatch(tok):
            out.append(tok)
        elif k + len(tok) < n:
            out.append(tok)
            k += len(tok)
        else:
            out.append(tok[:n - 1 - k] + "…")
            break
    return "".join(out) + ("\033[0m" if "\033" in s else "")


def paint(rows, color, cols):
    """Rows as short lines for a terminal `cols` wide: tree, state glyph, name, block bar, then
    numbers in columns, each with the word that says what it is: percent, time left, over,
    took or wait, elapsed of expected (or the expected total alone), and last a header's counts and
    a word or two. The tone colors glyph and bar, and a running row's track is a faint shade of
    it; a finished row is dim, one that wants a look is all in its color. A queued row stays at
    normal brightness, so waiting its turn doesn't read as paused. Names are cut, then the bar
    shortened, so the numbers stay on screen. A str row (an error) is one red line. A Link is
    its URL, uncut so it stays clickable."""
    live = [r for r in rows if isinstance(r, Row)]
    longest = max((len(r.pad) + 2 + len(r.name) for r in live), default=0)
    gonew, wantw = (max((len(r.dur[i]) for r in live), default=0) for i in (0, 1))
    nums = PCT + WHEN + gonew + wantw + 13  # "  53%     8m left   9m of ~17m"
    namew = min(longest, max(cols - nums - 12, 12))
    barw = max(10, min(40, cols - namew - nums - 22))
    for r in rows:
        if isinstance(r, str):
            yield sgr(color, SGR["fail"], cut(f"{GLYPH['fail']} {r}", cols))
            continue
        if isinstance(r, Link):
            yield sgr(color, "2", r.pad) + sgr(color, "4", r.url)
            continue
        if isinstance(r, Note):
            yield sgr(color, "2", cut(r.text, cols))
            continue
        hue = SGR[r.tone]
        loud = hue if r.tone in ALERT else "2" if r.tone == "ok" else ""
        track = f"{hue};2" if r.tone in ("run", "over") else "2"
        name = cut(r.name, namew - len(r.pad) - 2)
        done, rest = cells(r.frac, barw)
        num, word = r.when
        gone, want = r.dur
        soft = loud or "2"  # the words between the numbers
        out = (sgr(color, "2", r.pad) + sgr(color, hue, GLYPH[r.tone]) + " "
               + sgr(color, loud or ("" if r.pad else "1"), name)
               + " " * (namew - len(r.pad) - len(name)) + sgr(color, hue, done) + sgr(color, track, rest)
               + " " + sgr(color, loud, f"{r.pct:>{PCT}}")
               + " " + sgr(color, loud or ("1" if r.tone == "run" else hue), f"{num:>{WHEN}}")
               + " " + sgr(color, soft, f"{word:<4}")
               + "  " + sgr(color, loud, f"{gone:>{gonew}}") + sgr(color, soft, " of " if gone and want else "    ")
               + sgr(color, loud, f"{want:<{wantw}}"))
        room = cols - namew - barw - nums - 2
        for code, s in [(SGR[t], f"{GLYPH[t]}{n}") for t, n in r.counts] + [(loud or "2", r.extra)]:
            s = cut(s, room - 2)
            if not s:
                break
            out += "  " + sgr(color, code, s)
            room -= 2 + len(s)
        yield out


def title(color, s, n):
    """A section's title in at most n cells: state glyph, label, then the header's counts."""
    if s.head is None:
        return sgr(color, SGR["fail"], GLYPH["fail"]) + " " + sgr(color, TITLE, cut(s.label, n - 2))
    counts = [(SGR[t], f"{GLYPH[t]}{k}") for t, k in s.head.counts]
    room = n - 2 - sum(2 + len(c) for _, c in counts)
    if room < 8:  # a narrow panel: the label before the counts
        counts, room = [], n - 2
    return (sgr(color, SGR[s.head.tone], GLYPH[s.head.tone]) + " " + sgr(color, TITLE, cut(s.label, room))
            + "".join("  " + sgr(color, code, c) for code, c in counts))


def rule(color, corners, left, right, n):
    """A box edge: its corners around n cells of ' left ───── right ', right dropped if it
    doesn't fit."""
    lt, rt = f" {left} ", f" {right} " if right else ""
    if width(lt) + width(rt) > n:
        rt = ""
    return (sgr(color, EDGE, corners[0] + "─") + lt + sgr(color, EDGE, "─" * max(n - width(lt) - width(rt), 0))
            + rt + sgr(color, EDGE, "─" + corners[1]))


def panel(sections, color, cols, stamp=""):
    """Sections as one rounded box `cols` wide, after pwatch: each section's title in the
    edge above it (the box's top edge, then a divider), its rows inside, painted together so
    their columns line up across sections. The stamp, dim, ends the top edge. A row too
    long for a narrow box is cut; a Link's URL isn't, so it stays clickable, and runs past
    the right border instead."""
    inner = cols - 4
    body = list(paint([r for s in sections for r in s.rows], color, inner))
    side = sgr(color, EDGE, "│")
    out, at = [], 0
    for k, s in enumerate(sections):
        corners = "╭╮" if k == 0 else "├┤"
        right = sgr(color, "2", stamp) if k == 0 and stamp else ""
        out.append(rule(color, corners, title(color, s, inner - 2 - (len(stamp) + 2 if right else 0)), right, inner))
        for r, line in zip(s.rows, body[at:at + len(s.rows)]):
            line = line if isinstance(r, Link) else clip(line, inner)
            gap = inner - width(line)
            out.append(f"{side} {line}" + (f"{' ' * gap} {side}" if gap >= 0 else ""))
        at += len(s.rows)
    out.append(sgr(color, EDGE, "╰─" + "─" * inner + "─╯"))
    return out
