"""eta: time left for things in flight, estimated from how long the same thing took before.

Usage: eta [--all] [--steps] [--refresh] [--watch[=SECONDS]] [--until-done] [--notify CMD] [--panel] TARGET...

Targets:
{targets}

  --all         also list finished items with how long they took
  --steps       every step under each item (Actions job steps, Pulumi deployment steps)
  --refresh     ignore cached history
  --watch       redraw in place every 10 seconds (--watch=N: every N) until ctrl+c. A frame
                taller than the terminal scrolls: wheel, arrows, j/k, page up/down, g/G.
  --until-done  watch until everything seen in flight has finished, then print a summary
                and exit 0 if all of it succeeded, 1 if not (130 on ctrl+c). Before
                anything starts it waits, so it can be started ahead of a push or a print.
  --notify CMD  --until-done, then run CMD with the summary as its last argument and
                ETA_RESULT=ok|fail in its environment, e.g. --notify 'notify-send eta'
  --panel       on a terminal, a bordered panel: each target a section with its label,
                state and counts in the edge above it (eta-pane passes this)

On a terminal a row is glyphs and numbers: state, name, bar, percent, time left or over,
elapsed of ~expected, in color unless NO_COLOR is set, and several targets take one row
each plus their failed, stuck, waiting and paused items. Piped, rows are plain text that
says what each estimate rests on.
Read-only: sources only read, they never trigger, approve, pause or cancel anything.
Plugins: *.py files in {plugins}, tried before the built-in sources.
"""

import importlib.util
import os
import re
import select
import shlex
import shutil
import signal
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

try:  # terminal modes, for the keys that scroll a watch; not on Windows
    import termios
    import tty
except ImportError:
    termios = None

from . import core
from .core import ApiError, Link, Note, Opts, Row, Section, crumb, describe, render, rows
from .sources import github, moonraker, pulumi

# Order matters: the first source whose match() accepts a target wins, and Pulumi's
# org/project/stack shape accepts almost any three-part path.
BUILTIN = [github, moonraker, pulumi]
PLUGINS = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "eta" / "plugins"
WATCH = 10
KEYS = re.compile(rb"\x1b[\[O]([AB])|\x1b\[([56])~|([jkgG])")


def load_plugins():
    mods = []
    for f in sorted(PLUGINS.glob("*.py")):
        spec = importlib.util.spec_from_file_location(f"eta_plugin_{f.stem}", f)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mods.append(mod)
    return mods


def resolve(target, sources):
    """(source, ref) of the first source that accepts the target, or None."""
    return next(((s, r) for s in sources if (r := s.match(target)) is not None), None)


def nothing_text(items):
    if not items:
        return "nothing in flight"
    counts = ", ".join(f"{n} {r}" for r, n in Counter(i.result or "done" for i in items).most_common())
    return f"nothing in flight ({len(items)} finished: {counts})"


def current(i, seen):
    """Done and part of the target now: not a past item listed for context, or seen in flight."""
    return i.state == "done" and (not i.history or i.name in seen)


def header_row(label, items, seen):
    """A target's header row: the bar and numbers of its slowest item in flight (while that
    one is still queued, the time since the first of the others started against the time
    left), and counts: ✓ succeeded and ✗ failed (current ones), ● in flight, ⚠ stuck."""
    live = [i for i in items if i.state != "done"]
    ended = [i for i in items if current(i, seen)]
    bad = sum(not i.ok for i in ended)
    moving = [i for i in live if not core.stuck(i)]
    counts = tuple((t, n) for t, n in (("ok", len(ended) - bad), ("fail", bad), ("run", len(moving)),
                                       ("stuck", len(live) - len(moving))) if n)
    tally = " ".join(f"{core.GLYPH[t]}{n}" for t, n in counts)
    if not live:
        if not ended:
            return Row("", label, None, "idle", nothing_text(items))
        began = min((i.started for i in ended if i.started), default=None)
        last = max((i.finished for i in ended if i.finished), default=None)
        return Row("", label, 1.0, "fail" if bad else "ok", f"done  {tally}",
                   when=(core.fmt(last - began), "took") if began and last else ("", ""), counts=counts)
    if moving:
        slow = max(moving, key=lambda i: core.remaining(i) or 0)
        left = core.remaining(slow)
        when = core.left_text(left) if left is not None else "queued" if core.not_started(slow) else "running"
    else:
        slow, left, when = live[0], None, "stuck?"
    d = describe(slow)
    frac, tone, pct, dur = d.frac, d.tone, d.pct, d.dur
    began = min((i.started for i in moving if i.started), default=None)
    if frac is None and left is not None and began:
        gone = time.time() - began
        frac, tone = gone / (gone + left), "run"
        pct, dur = core.percent(frac), (core.fmt(gone), core.about(gone + left))
    return Row("", label, frac, "fail" if bad else tone, f"{when}  {tally}", pct, d.when, dur, counts=counts)


def picked(items, opts, seen, several, term):
    """The items a target shows: what's in flight, plus its current failures (see `current`;
    `seen` holds the names seen in flight while watching), or everything with --all. For a
    terminal (`term`), among several targets only failed, stuck, waiting and paused ones
    (all with --all or --steps)."""
    shown = items if opts.all else [i for i in items if i.state != "done" or (not i.ok and current(i, seen))]
    if term and several and not (opts.all or opts.steps):
        shown = [i for i in shown if describe(i).tone in core.ALERT]
    return shown


def target_rows(label, items, opts, seen, several, term):
    """Rows for one target's `picked` items. Among several targets a header row leads and
    the rest hang under it. For a terminal (`term`) a lone target gets the header too unless
    it has exactly one row. Without a header, a lone row carries the label in front of its
    name (`crumb`)."""
    shown = picked(items, opts, seen, several, term)
    if several or (term and len(shown) != 1):
        return [header_row(label, items, seen)] + rows(shown, opts.steps, "")
    if not shown:
        return [f"{label}: {nothing_text(items)}"]
    out = rows(shown, opts.steps)
    if len(shown) == 1:
        out[0] = out[0]._replace(name=crumb(label, out[0].name))
    return out


def rank(result, seen):
    """Where a target sorts among several on a terminal: 0 in flight or erroring, 1 failed,
    2 the rest."""
    if isinstance(result, str) or any(i.state != "done" for i in result[1]):
        return 0
    return 1 if any(not i.ok and current(i, seen) for i in result[1]) else 2


def arrange(entries, seen):
    """Several targets on a terminal: in flight first, then failed, then the rest (each group
    in the order given), their labels without the leading path they all share."""
    labels = [r[0] for _, r in entries if not isinstance(r, str)]
    skip = os.path.commonprefix(labels).rfind("/") + 1
    return sorted(((t, r if isinstance(r, str) else (r[0][skip:], r[1])) for t, r in entries),
                  key=lambda e: rank(e[1], seen.get(e[0], set())))


def unseen(rows, links):
    """rows without a Link already in `links` (jobs of one run waiting on one approval), which
    takes the ones kept."""
    out = []
    for row in rows:
        if isinstance(row, Link):
            if row.url in links:
                continue
            links.add(row.url)
        out.append(row)
    return out


def frame(entries, opts, seen, term):
    """Rows for (target, (label, items) or error text) entries, in the order given, or for
    several on a terminal (`term`) in `arrange`'s order. A link already shown higher up is
    left out."""
    several = len(entries) > 1
    if term and several:
        entries = arrange(entries, seen)
    out, links = [], set()
    for t, r in entries:
        out += unseen([r] if isinstance(r, str) else target_rows(*r, opts, seen.get(t, set()), several, term), links)
    return out


def bare(label, name):
    """A row's name without its target's label in front, which the section's edge shows."""
    rest = name[len(label):].lstrip(" ›") if name.startswith(label) else ""
    return rest or name


def sections(entries, opts, seen):
    """A panel's sections (--panel), one per target, several in `arrange`'s order. The edge
    above a section has the target's label, the header row's state glyph and, over several
    rows, its counts. Inside, the rows a terminal shows (see `picked`; a target with exactly
    one to show shows it among several too) without the label in front, led by an `all` row
    (the header's bar and numbers) unless there's exactly one. A target with nothing in
    flight shows its one current finished item if it has one, else what `nothing_text` says.
    A link already shown higher up is left out."""
    several = len(entries) > 1
    if several:
        entries = arrange(entries, seen)
    out, links = [], set()
    for t, r in entries:
        if isinstance(r, str):
            out.append(Section(t, None, [r.removeprefix(f"{t}: ")]))
            continue
        label, items = r
        s = seen.get(t, set())
        head = header_row(label, items, s)
        full = picked(items, opts, s, False, True)
        shown = full if len(full) == 1 else picked(items, opts, s, several, True)
        if not shown and all(i.state == "done" for i in items):
            ended = [i for i in items if current(i, s)]
            if not ended:
                out.append(Section(label, head, [Note(nothing_text(items))]))
                continue
            shown = ended if len(ended) == 1 else []
        body = [x._replace(name=bare(label, x.name)) if isinstance(x, Row) and not x.pad else x
                for x in unseen(rows(shown, opts.steps), links)]
        # One row for the whole target, not one alert left of several in flight.
        if len(full) == 1 or (not full and len(shown) == 1):
            head = head._replace(counts=())
        else:
            body.insert(0, head._replace(name="all", counts=()))
        out.append(Section(label, head, body))
    return out


def outcome(label, items, seen):
    """(all succeeded, one-line summary) for the items seen in flight plus the target's
    current failures (see `current`), so a check that had already failed when the watch
    began still fails it. None when there's nothing to judge."""
    names = set(seen) | {i.name for i in items if not i.ok and current(i, seen)}
    if not names:
        return None
    done = {}
    for i in items:  # with twin names, a failure wins
        if i.state == "done" and i.name in names and (i.name not in done or not i.ok):
            done[i.name] = i
    failed = sorted(n for n in names if n in done and not done[n].ok)
    unknown = sorted(n for n in names if n not in done)  # gone from the source's list
    if len(names) == 1 and not unknown:
        it = done[next(iter(names))]
        text = f"{crumb(label, it.name)}: {describe(it).text}"
    else:
        text = f"{label}: {len(names) - len(failed) - len(unknown)} of {len(names)} succeeded"
        text += f", failed: {', '.join(failed)}" if failed else ""
        text += f", result unknown: {', '.join(unknown)}" if unknown else ""
    return not failed and not unknown, text


def scroll(data, top, page, bottom):
    """The frame's top row after the keys in `data`: up/down or k/j one row (on the alternate
    screen the wheel sends the arrows), page up/down a screen, g/G to either end."""
    for m in KEYS.finditer(data):
        key = m[1] or m[2] or m[3]
        top = max(0, min(bottom, {b"A": top - 1, b"k": top - 1, b"B": top + 1, b"j": top + 1,
                                  b"5": top - page, b"6": top + page, b"g": 0, b"G": bottom}[key]))
    return top


def pressed(keys, wait):
    """What was typed within `wait` seconds, b"" for nothing. Without `keys`, only the wait."""
    if keys and select.select([0], [], [], wait)[0]:
        return os.read(0, 4096)
    if not keys:
        time.sleep(wait)
    return b""


def watch(resolved, opts, color, every, until_done, panel):
    """Redraw every target each `every` seconds. On a terminal the frame goes on the
    alternate screen, drawn over the last one line by line (no flicker) with line wrap off,
    as a bordered panel with `panel` (the time of the last fetch in its top edge).
    A frame taller than the terminal scrolls (see `scroll`), and a mark after its last row
    on screen (in a panel, at its right border) counts the rows above and below, ↑N ↓N, in
    the color of the worst of them.
    A resize redraws the last round at the new size right away. On the way out the last
    frame goes to the normal screen. Otherwise frames follow each other, a time under each.
    Fetch errors stay in the frame and the next round retries.
    Returns None on ctrl+c, else (ok, summary) once until_done sees everything finish."""
    term = sys.stdout.isatty()
    winch = getattr(signal, "SIGWINCH", None) if term else None
    # Keys only from a terminal this process is in the foreground of: changing its modes
    # from the background would stop the process.
    keys = bool(term and termios and sys.stdin.isatty() and os.tcgetpgrp(0) == os.getpgrp())
    modes = termios.tcgetattr(0) if keys else None
    resized = False
    top = bottom = 0
    painted = []  # the whole last frame

    def on_winch(*_):
        nonlocal resized
        resized = True

    def draw():
        nonlocal top, bottom, painted
        cols, height = shutil.get_terminal_size()
        if panel:
            found = sections(entries, opts, seen)
            painted, marks = core.panel(found, color, cols, stamp), core.tones(found)
        else:
            found = frame(entries, opts, seen, True)
            painted, marks = list(core.paint(found, color, cols)), [core.tone(r) for r in found]
        bottom = max(0, len(painted) - height)
        top = min(top, bottom)
        # Erase only after short lines and below the last one: with line wrap off, the cursor
        # parks on the last column of a full line (a panel's), and an erase takes that cell too.
        shown = painted[top:top + height]
        out = ("\033[H" + "\n".join(line + ("\033[K" if core.width(line) < cols else "") for line in shown)
               + ("\n\033[J" if len(shown) < height else ""))
        hidden = marks[:top] + marks[top + height:]
        if hidden:
            mark = " " + " ".join(f"{a}{n}" for a, n in (("↑", top), ("↓", bottom - top)) if n) + " "
            worst = next((t for t in core.ALERT if t in hidden), None)
            last = core.width(painted[top + height - 1])
            col = max(cols - len(mark) - 1, 1) if panel else min(last + 3, max(cols - len(mark) + 1, 1))
            out += f"\033[{height};{col}H" + core.sgr(color, f"{core.SGR[worst]};7" if worst else "2;7", mark)
        sys.stdout.write(out)
        sys.stdout.flush()

    seen = {t: set() for t, _ in resolved}  # names seen in flight, per target
    first = True
    try:
        if term:  # alternate screen, no cursor, no wrap, and the wheel as arrow keys there
            sys.stdout.write("\033[?1049h\033[?25l\033[?7l\033[?1007h")
        if keys:
            tty.setcbreak(0)
        if winch:
            signal.signal(winch, on_winch)
        while True:
            entries, fetched, settled = [], {}, True
            for t, (src, ref) in resolved:
                try:
                    label, items = fetched[t] = src.items(ref, opts)
                except ApiError as e:
                    entries.append((t, f"{t}: error: {e}"))
                    settled = False
                    continue
                live = {i.name for i in items if i.state != "done"}
                seen[t] |= live
                settled = settled and not live
                entries.append((t, (label, items)))
            stamp = time.strftime("%H:%M:%S")
            core.refresh = False  # --refresh applies to the first round only
            done = until_done and settled and any(seen.values())
            if term:
                draw()
            else:
                lines = [*render(frame(entries, opts, seen, False)), time.strftime("%H:%M:%S")]
                sys.stdout.write(("" if first else "\n") + "\n".join(lines) + "\n")
                sys.stdout.flush()
            if done:
                results = [r for t, names in seen.items() if (r := outcome(*fetched[t], names))]
                return all(ok for ok, _ in results), "; ".join(text for _, text in results)
            first = False
            end = time.monotonic() + every
            while (left := end - time.monotonic()) > 0:
                typed = pressed(keys, min(left, 0.5))
                if typed or resized:
                    resized = False
                    top = scroll(typed, top, shutil.get_terminal_size().lines, bottom)
                    draw()
    except KeyboardInterrupt:
        return None
    finally:
        if winch:
            signal.signal(winch, signal.SIG_DFL)
        if keys:
            termios.tcsetattr(0, termios.TCSAFLUSH, modes)
        if term:
            sys.stdout.write("\033[?7h\033[?25h\033[?1049l" + "".join(line + "\n" for line in painted))
            sys.stdout.flush()


def notify(cmd, ok, summary):
    try:
        p = subprocess.run(shlex.split(cmd) + [summary], env={**os.environ, "ETA_RESULT": "ok" if ok else "fail"})
    except OSError as e:
        print(f"--notify: {e}", file=sys.stderr)
        return
    if p.returncode:
        print(f"--notify: {cmd} exited {p.returncode}", file=sys.stderr)


def usage(sources):
    return __doc__.format(targets="\n".join(s.USAGE for s in sources if getattr(s, "USAGE", None)),
                          plugins=PLUGINS).strip()


def main(argv):
    sources = load_plugins() + BUILTIN
    flags, targets, every, cmd, bad = set(), [], None, None, False
    args = iter(argv)
    for a in args:
        if a in ("--all", "--steps", "--refresh", "--until-done", "--panel"):
            flags.add(a)
        elif m := re.fullmatch(r"--watch(?:=(\d+))?", a):
            bad |= every is not None or int(m[1] or WATCH) < 1
            every = int(m[1] or WATCH)
        elif a == "--notify" or a.startswith("--notify="):
            bad |= cmd is not None
            cmd = a[len("--notify="):] if "=" in a else next(args, "")
            bad |= not cmd.strip() or cmd.startswith("--")
        elif a.startswith("--"):
            bad = True
        else:
            targets.append(a)
    if not targets or bad:
        print(usage(sources), file=sys.stderr)
        return 2
    until_done = "--until-done" in flags or cmd is not None
    core.refresh = "--refresh" in flags
    opts = Opts(all="--all" in flags, steps="--steps" in flags)
    term = sys.stdout.isatty()
    color = term and not os.environ.get("NO_COLOR")
    resolved = [(t, resolve(t, sources)) for t in targets]
    unrecognized = [t for t, r in resolved if r is None]
    for t in unrecognized:
        print(f"{t}: error: unrecognized target", file=sys.stderr)
    if every or until_done:
        if unrecognized:
            return 1
        result = watch(resolved, opts, color, every or WATCH, until_done, "--panel" in flags)
        if result is None:
            return 130 if until_done else 0
        ok, summary = result
        print(summary, flush=True)
        if cmd:
            notify(cmd, ok, summary)
        return 0 if ok else 1
    rc = 1 if unrecognized else 0
    entries = []
    for t, (src, ref) in (r for r in resolved if r[1] is not None):
        try:
            entries.append((t, src.items(ref, opts)))
        except ApiError as e:
            print(f"{t}: error: {e}", file=sys.stderr)
            rc = 1
    if entries:
        cols = shutil.get_terminal_size().columns
        if term and "--panel" in flags:
            lines = core.panel(sections(entries, opts, {}), color, cols)
        else:
            found = frame(entries, opts, {}, term)
            lines = core.paint(found, color, cols) if term else render(found)
        print(*lines, sep="\n", flush=True)
    return rc


def run():
    sys.exit(main(sys.argv[1:]))
