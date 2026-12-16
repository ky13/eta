"""pwatch: one Moonraker printer (Klipper, Kalico) as a live panel for a small pane.

Rounded panels in the style of Textual apps: a two-row progress bar across the top, and under it a
job panel, one panel per temperature with a sparkline, and a motion panel, as many as the
width allows (what doesn't fit moves to a footer line). Made for 9 to 12 rows; shorter panes
get thinner bars and graphs. One Moonraker request per poll, GET only, nothing sent to the
printer.

- Time left is eta's print estimate (sources/moonraker.py), so it matches `eta print:HOST`.
- The layer comes from the G-code's own layer markers (;LAYER_CHANGE from Orca, Prusa and
  Bambu, ;LAYER: from Cura), read once per file in the background, because Orca's G-code
  never tells Klipper the layer. Klipper's own count (SET_PRINT_STATS_INFO) wins when it has one.
- Sparklines and trends start from Moonraker's temperature store (the last 20 minutes).
"""

import argparse
import bisect
import math
import os
import re
import select
import shutil
import signal
import sys
import termios
import threading
import time
import tty
from collections import deque
from datetime import datetime
from urllib.parse import quote, urlparse
from urllib.request import urlopen

from .core import EDGE, EIGHTHS, TITLE, ApiError, fmt, http_json
from .sources import moonraker

OBJECTS = ("print_stats", "virtual_sdcard", "display_status", "toolhead", "extruder", "heater_bed",
           "fan", "gcode_move", "motion_report", "webhooks", "stepper_enable")
HISTORY = 1200      # seconds of temperature kept for sparklines, as long as Moonraker's own store
RATE_WINDOW = 60    # seconds the °/min trend is fitted over
NEAR = 2.0          # °C from target counts as holding it
SPARK = "▁▂▃▄▅▆▇█"

# Panel widths, and the pane widths from which the job and motion panels get a place
# beside the temperatures (each temperature panel gets at least TEMP_MIN).
JOB_W, MOTION_W, TEMP_MIN, TEMP_FLOOR = 40, 34, 24, 18
WITH_JOB = JOB_W + 3 * TEMP_MIN + 2          # 114
WITH_MOTION = WITH_JOB + MOTION_W - 2        # 146

COLOR = not os.environ.get("NO_COLOR")
DIM, BOLD = "2", "1"
GREEN, YELLOW, ORANGE, RED, BLUE = "38;5;114", "38;5;221", "38;5;215", "38;5;203", "38;5;75"
TRACK = "38;5;237"  # the unfilled part of the progress bar
ANSI = re.compile(r"(\033\[[0-9;]*m)")


# ---- text with colour ----

def c(code, s):
    return f"\033[{code}m{s}\033[0m" if COLOR and code else str(s)


def width(s):
    return len(ANSI.sub("", s))


def clip(s, w):
    """s cut to w visible cells, ending in … when cut. Escapes are kept, so colours stay closed."""
    if width(s) <= w:
        return s
    if w <= 0:
        return ""
    out, n = [], 0
    for tok in ANSI.split(s):
        if ANSI.fullmatch(tok):
            out.append(tok)
        elif n + len(tok) < w:
            out.append(tok)
            n += len(tok)
        else:
            out.append(tok[:w - 1 - n] + "…")
            break
    return "".join(out) + ("\033[0m" if COLOR else "")


def pad(s, w):
    s = clip(s, w)
    return s + " " * (w - width(s))


def spread(left, right, w):
    """left and right ends of one w-wide line; left is cut first."""
    left = clip(left, max(w - width(right) - 1, 0))
    return left + " " * max(w - width(left) - width(right), 0) + right


def label(s):
    return c(DIM, s)


def clock(t):
    d = datetime.fromtimestamp(t)
    return d.strftime("%H:%M") if d.date() == datetime.now().date() else d.strftime("%a %H:%M")


def ago(sec):
    if sec < 60:
        return "just now"
    return f"{fmt(sec)} ago" if sec < 48 * 3600 else f"{sec // 86400:.0f} days ago"


# ---- boxes and bars ----

def edge(left, right, n):
    """n cells of a box edge: ' left ───── right ', either end optional."""
    lt = f" {left} " if left else ""
    rt = f" {right} " if right else ""
    lt = clip(lt, max(n - width(rt), 0))
    return lt + c(EDGE, "─" * max(n - width(lt) - width(rt), 0)) + rt


def panel(title, lines, w, h, right=""):
    """A rounded box w wide and h tall, title and right in its top edge, lines inside."""
    inner = w - 4
    if not width(right) or width(title) + width(right) + 5 > inner:  # the title wins the top edge
        right = ""
    out = [c(EDGE, "╭─") + edge(title, right, inner) + c(EDGE, "─╮")]
    body = (list(lines) + [""] * h)[:max(h - 2, 0)]
    out += [c(EDGE, "│") + " " + pad(ln, inner) + " " + c(EDGE, "│") for ln in body]
    out.append(c(EDGE, "╰─") + c(EDGE, "─" * inner) + c(EDGE, "─╯"))
    return out


def beside(*boxes):
    return ["".join(rows) for rows in zip(*boxes)]


def bar(frac, w, code):
    """A progress bar w cells wide: filled in code, the rest a dim track."""
    cells = max(0.0, min(frac, 1.0)) * w
    full, part = int(cells), int((cells - int(cells)) * 8)
    part = part if full < w else 0
    if not COLOR:
        return "█" * full + (EIGHTHS[part - 1] if part else "") + "░" * (w - full - bool(part))
    tip = f"\033[{code};48;5;237m{EIGHTHS[part - 1]}\033[0m" if part else ""
    return c(code, "█" * full) + tip + c(TRACK, "█" * (w - full - bool(part)))


def graph(vals, lo, hi, w, h):
    """vals (None for no data) as an h-row bar graph, 8 steps per row."""
    steps = 8 * h
    levels = [None if v is None else 1 + round((v - lo) / (hi - lo) * (steps - 1)) for v in vals[-w:]]
    rows = []
    for r in range(h):
        floor = (h - 1 - r) * 8
        rows.append("".join(" " if lv is None or lv <= floor else
                            "█" if lv - floor >= 8 else SPARK[lv - floor - 1] for lv in levels))
    return rows


# ---- the printer ----

class Printer:
    def __init__(self, base, extra_sensors=()):
        self.base = base
        host = urlparse(base).hostname
        self.name = host if host[0].isdigit() else host.split(".")[0]
        self.extra = set(extra_sensors)
        self.ready = False
        self.st = None
        self.error = None
        self.polled = None
        self.key = None
        self.file = None
        self.meta, self.jobs = {}, []
        self.layers = {}  # filename -> (start offsets, Z of each layer), or None while reading

    def get(self, path, timeout=5):
        return http_json(f"{self.base}/{path}", timeout=timeout)["result"]

    def setup(self):
        objs = self.get("printer/objects/list")["objects"]
        sensors = [o for o in objs if o.startswith("temperature_sensor ")
                   and ("chamber" in o or o.split(" ", 1)[1] in self.extra)]
        self.temps = [o for o in ("extruder", "heater_bed") if o in objs] + sensors
        self.query = "printer/objects/query?" + "&".join(
            quote(o) for o in dict.fromkeys(OBJECTS + tuple(self.temps)) if o in objs)
        settings = self.get("printer/objects/query?configfile=settings")["status"]["configfile"]["settings"]
        dia = settings.get("extruder", {}).get("filament_diameter", 1.75)
        self.area = math.pi * dia * dia / 4
        self.hist = {t: deque() for t in self.temps}
        store = self.get("server/temperature_store?include_monitors=false")
        now = time.time()
        for t in self.temps:
            seq = (store.get(t) or {}).get("temperatures") or []
            self.hist[t].extend((now - len(seq) + 1 + i, v) for i, v in enumerate(seq))  # 1 s apart
        self.ready = True

    def poll(self):
        if not self.ready:
            self.setup()
        st = self.get(self.query)["status"]
        now = time.time()
        for t in self.temps:
            h = self.hist[t]
            h.append((now, st[t]["temperature"]))
            while h[0][0] < now - HISTORY:
                h.popleft()
        ps = st["print_stats"]
        fn, state = ps["filename"], ps["state"]
        if (fn, state) != self.key:  # a new job, or one that changed state: its history moved
            self.key = (fn, state)
            self.jobs = self.get("server/history/list?limit=200&order=desc")["jobs"]
            if fn != self.file:
                self.file, self.meta = fn, {}
                if fn:
                    try:
                        self.meta = self.get(f"server/files/metadata?filename={quote(fn)}")
                    except ApiError:  # deleted or renamed since it was printed
                        pass
        if state in moonraker.LIVE and fn and fn not in self.layers:
            self.layers[fn] = None
            threading.Thread(target=self.read_layers, args=(fn,), daemon=True).start()
        self.st, self.polled, self.error = st, now, None

    def read_layers(self, fn):
        starts, zs, pos, want_z = [], [], 0, False
        try:
            with urlopen(f"{self.base}/server/files/gcodes/{quote(fn)}", timeout=60) as r:
                for line in r:
                    if line.startswith((b";LAYER_CHANGE", b";LAYER:")):
                        starts.append(pos)
                        zs.append(None)
                        want_z = True
                    elif want_z and line.startswith(b";Z:"):
                        zs[-1] = float(line[3:])
                        want_z = False
                    pos += len(line)
        except (OSError, ValueError):
            starts, zs = [], []
        self.layers[fn] = (starts, zs)

    # ---- what the panel shows, from the last poll ----

    def live(self):
        return self.st["webhooks"]["state"] == "ready" and self.st["print_stats"]["state"] in moonraker.LIVE

    def layer(self):
        """(current, total, Z of current or None), or None when unknown. Current is 0 while
        the start G-code runs."""
        ps, sd = self.st["print_stats"], self.st["virtual_sdcard"]
        info = ps.get("info") or {}
        if info.get("current_layer") and info.get("total_layer"):
            return info["current_layer"], info["total_layer"], None
        lay = self.layers.get(ps["filename"])
        if not lay or not lay[0]:
            return None
        starts, zs = lay
        n = bisect.bisect_right(starts, sd["file_position"])
        return n, len(starts), zs[n - 1] if n else None

    def temp(self, name):
        """(temperature, target or None, °/min over the last minute or None)."""
        o = self.st[name]
        h = self.hist[name]
        pts = [(t, v) for t, v in h if t >= h[-1][0] - RATE_WINDOW]
        rate = None
        if len(pts) >= 5 and pts[-1][0] - pts[0][0] >= RATE_WINDOW / 2:
            mt = sum(t for t, _ in pts) / len(pts)
            mv = sum(v for _, v in pts) / len(pts)
            var = sum((t - mt) ** 2 for t, _ in pts)
            rate = 60 * sum((t - mt) * (v - mv) for t, v in pts) / var if var else None
        return o["temperature"], o.get("target"), rate

    def history(self, name, w):
        """The last HISTORY seconds of a temperature as w bucket means (None where there's no
        data), with the lowest and highest bucket."""
        h = self.hist[name]
        if w < 1 or not h:
            return [None] * max(w, 0), 0.0, 0.0
        end = h[-1][0]
        span = HISTORY / w
        sums, counts = [0.0] * w, [0] * w
        for t, v in h:
            i = min(int((t - (end - HISTORY)) / span), w - 1)
            if i >= 0:
                sums[i] += v
                counts[i] += 1
        vals = [s / n if n else None for s, n in zip(sums, counts)]
        known = [v for v in vals if v is not None]
        return vals, min(known), max(known)

    def estimate(self):
        """(progress 0..1, print seconds so far, expected total or None, basis text or None)."""
        st = self.st
        ps, meta = st["print_stats"], self.meta
        elapsed = ps["print_duration"]
        progress = st["display_status"]["progress"] or st["virtual_sdcard"]["progress"]
        expected, basis = moonraker.estimate(meta.get("estimated_time"), ps["filename"], elapsed,
                                             progress, self.jobs)
        if expected is None and progress > 0.01:
            expected = elapsed / progress
        return progress, elapsed, expected, basis


# ---- panel contents ----

def state_of(p):
    """(glyph and word, colour) for the header."""
    st = p.st
    wh = st["webhooks"]
    if wh["state"] != "ready":
        return f"✗ klipper {wh['state']}", RED
    ps = st["print_stats"]
    if ps["state"] == "printing":
        return ("◐ preparing", YELLOW) if not ps["print_duration"] else ("● printing", GREEN)
    if ps["state"] == "paused":
        return "‖ paused", YELLOW
    if ps["state"] == "error":
        return "✗ error", RED
    heaters = [p.temp(t) for t in p.temps if p.st[t].get("target")]
    if any(v < tgt - NEAR for v, tgt, _ in heaters):
        return "◐ heating", ORANGE
    if heaters:
        return "● holding", ORANGE
    return "○ idle", DIM


def layer_text(p, short=False):
    lay = p.layer()
    if lay:
        return f"L{lay[0] or '–'}/{lay[1]}" if short else f"{label('layer')} {c(BOLD, lay[0] or '–')} / {lay[1]}"
    total = p.meta.get("layer_count")
    reading = p.layers.get(p.st["print_stats"]["filename"], 0) is None
    if short:
        return f"L?/{total}" if total else ""
    return f"{label('layer')} {'reading…' if reading else '?'}" + (f" / {total}" if total else "")


def progress_box(p, w, bar_h, with_job):
    """The top panel: the bar with percent and time left beside it (live), else the last job."""
    st = p.st
    word, code = state_of(p)
    title = f"{c(TITLE, p.name)} {c(code, word)}"
    ps = st["print_stats"]
    if p.live():
        title += f"  {moonraker.stem(ps['filename'])}"
    stamp = c(RED, f"offline {fmt(time.time() - p.polled)}: {p.error}") if p.error else label(
        datetime.fromtimestamp(p.polled).strftime("%H:%M:%S"))
    inner = w - 4
    if st["webhooks"]["state"] != "ready":
        msg = (st["webhooks"].get("state_message") or "").splitlines() or [st["webhooks"]["state"]]
        return panel(title, [c(RED, m) for m in msg], w, bar_h + 2, stamp)
    if not p.live():
        return panel(title, idle_lines(p), w, bar_h + 2, stamp)

    progress, elapsed, expected, basis = p.estimate()
    paused, preparing = ps["state"] == "paused", not elapsed
    pct = c(BOLD, f"{progress * 100:.1f}%")
    if preparing:
        when = f"~{fmt(expected)} once printing" if expected else "not extruding yet"
    elif paused:
        when = c(YELLOW, "paused")
    elif expected is None:
        when = ""
    elif elapsed > expected:
        when = c(YELLOW, f"over by {fmt(elapsed - expected)}")
    else:
        when = f"{c(BOLD, '~' + fmt(expected - elapsed))} left"
    if not with_job and (lt := layer_text(p, short=True)):
        when += label(f"  {lt}")
    tails = [pct, when] if bar_h > 1 else [f"{pct}  {when}"]
    tw = min(max(width(t) for t in tails) + 1, inner // 2)
    b = bar(progress, inner - tw - 2, YELLOW if paused else GREEN)
    lines = [f"{b}  {pad(tails[i] if i < len(tails) else '', tw)}" for i in range(bar_h)]
    return panel(title, lines, w, bar_h + 2, stamp)


def idle_lines(p):
    last = next((j for j in p.jobs if j["status"] != "in_progress"), None)
    if not last:
        return [label("no jobs yet")]
    ok = last["status"] == "completed"
    took = last.get("print_duration") or 0
    end = last.get("end_time")
    return [c(GREEN if ok else RED, f"{'✓' if ok else '✗'} {last['status']}")
            + (f" in {fmt(took)}" if took else "") + f"  {moonraker.stem(last['filename'])}",
            label(f"ended {clock(end)}, {ago(time.time() - end)}") if end else ""]


def job_box(p, w, h):
    st = p.st
    if not p.live():  # between prints: the toolhead
        th = st["toolhead"]
        pos = th["position"]
        steppers = (st.get("stepper_enable") or {}).get("steppers") or {}
        if th["homed_axes"]:
            homed = c(GREEN, f"homed {th['homed_axes']}")
        else:
            homed = c(YELLOW, "not homed") + (label(" · motors off") if steppers and not any(steppers.values()) else "")
        lines = [homed, label(f"X {pos[0]:.0f}  Y {pos[1]:.0f}  Z {pos[2]:.2f}") if th["homed_axes"] else ""]
        return panel(c(TITLE, "toolhead"), lines, w, h)
    ps, meta = st["print_stats"], p.meta
    progress, elapsed, expected, basis = p.estimate()
    lay = p.layer()
    height = meta.get("object_height")
    z = (lay and lay[2]) or st["gcode_move"]["gcode_position"][2]
    zs = f"{label('Z')} {z:.2f}" + (f" / {height:.2f}" if height else "")
    done = (f" · {label('done')} {c(BOLD, clock(time.time() + expected - elapsed))}"
            if expected is not None and elapsed and ps["state"] == "printing" and elapsed < expected else "")
    used, total = ps["filament_used"], meta.get("filament_total")
    fil = f"{label('filament')} {used / 1000:.1f}" + (f" / {total / 1000:.1f} m" if total else " m")
    if total and meta.get("filament_weight_total"):
        g = meta["filament_weight_total"]
        fil += f" · {used / total * g:.0f} / {g:.0f} g"
    lines = [f"{layer_text(p)} · {zs}", f"{label('printed')} {fmt(elapsed) if elapsed else '0m'}{done}", fil]
    if basis:
        lines.append(label(basis))
    return panel(c(TITLE, "job"), lines, w, h)


NAMES = {"extruder": "nozzle", "heater_bed": "bed"}


def temp_box(p, name, w, h):
    v, tgt, rate = p.temp(name)
    shown = NAMES.get(name) or re.sub(r"_temp$", "", name.split(" ", 1)[-1])
    trend = ""
    if tgt is None:  # a sensor
        code, goal = None, ""
    elif tgt == 0:
        code, goal = (BLUE if v > 40 else DIM), label(" off")
    elif v < tgt - NEAR:
        code, goal = ORANGE, f" → {tgt:.0f}"
        if rate and rate > 0.5:
            trend = f"~{fmt(60 * (tgt - v) / rate)}"
    elif v > tgt + NEAR:
        code, goal = BLUE, f" → {tgt:.0f}"
    else:
        code, goal = GREEN, f" / {tgt:.0f}"
    if not trend and rate is not None and abs(rate) >= 0.3:
        trend = f"{'↑' if rate > 0 else '↓'}{abs(rate):.1f}°/m"
    inner = w - 4
    if inner < 24:  # a narrow panel: whole degrees and no spaces, so the title fits
        goal = goal.replace(" ", "")
        title = f"{c(TITLE, shown)} {c(code or BOLD, f'{v:.0f}°')}{goal}"
    else:
        title = f"{c(TITLE, shown)} {c(code or BOLD, f'{v:.1f}°')}{goal}"
    body = h - 2
    scale = body >= 3  # a row under the graph for its range
    vals, lo, hi = p.history(name, inner)
    if hi - lo < 5:  # a steady temperature stays a flat line, not magnified noise
        mid = (hi + lo) / 2
        glo, ghi = mid - 2.5, mid + 2.5
    else:
        glo, ghi = lo, hi
    lines = [c(code or DIM, row) for row in graph(vals, glo, ghi, inner, body - scale)]
    if scale:
        lines.append(label(spread(f"{lo:.0f}–{hi:.0f}°", "20 min", inner)))
    return panel(title, lines, w, h, label(trend))


def factor(name, f):
    s = f"{name} {f * 100:.0f}%"
    return c(YELLOW, s) if abs(f - 1) > 1e-6 else s


def motion_bits(p):
    """(live readings, settings) as short strings."""
    st = p.st
    gm, ex, mr = st["gcode_move"], st["extruder"], st["motion_report"]
    fan = st["fan"]["speed"]
    printing = st["print_stats"]["state"] == "printing"
    live = [f"{label('fan')} {fan * 100:.0f}%" if fan else f"{label('fan')} off",
            f"{mr['live_velocity']:.0f} {label('mm/s')}" if printing else "",
            f"{mr['live_extruder_velocity'] * p.area:.1f} {label('mm³/s')}" if printing else ""]
    settings = [factor("speed", gm["speed_factor"]), factor("flow", gm["extrude_factor"]),
                f"{label('PA')} {ex.get('pressure_advance', 0):.3f}"]
    return live, settings, f"{label('z-offset')} {gm['homing_origin'][2]:+.3f}"


def motion_box(p, w, h):
    live, settings, z = motion_bits(p)
    half = (w - 4) // 2
    lines = [pad(a, half) + b for a, b in zip(live, settings)]
    return panel(c(TITLE, "motion"), lines, w, h, z)


def footer(p, w):
    live, settings, z = motion_bits(p)
    return pad(" " + label(" · ").join([b for b in live if b] + settings + [z]), w)


# ---- the frame ----

def frame(p, cols, rows):
    if p.st is None:
        return [clip(f"{p.name}: " + (c(RED, p.error) if p.error else "connecting…"), cols)]
    temps = list(p.temps)
    with_job = cols >= WITH_JOB
    with_motion = cols >= WITH_MOTION
    if cols < 40 or rows < 6:
        return small(p, cols, rows)
    avail = rows - (not with_motion)  # the footer line carries motion when its panel doesn't fit
    bar_h = 1 if avail < 9 else 3 if avail >= 14 else 2
    body = min(avail - bar_h - 4, 5)
    if body < 1:  # room for the progress panel only
        return progress_box(p, cols, min(max(avail - 2, 1), 2), False)[:rows]
    side = (JOB_W if with_job else 0) + (MOTION_W if with_motion else 0)
    while len(temps) > 1 and (cols - side) // len(temps) < TEMP_FLOOR:
        temps.pop()  # chambers and extra sensors go first, then the bed
    tw = (cols - side) // len(temps)
    boxes = [job_box(p, JOB_W, body + 2)] if with_job else []
    boxes += [temp_box(p, t, tw + ((cols - side) % len(temps) if i == len(temps) - 1 else 0), body + 2)
              for i, t in enumerate(temps)]
    if with_motion:
        boxes.append(motion_box(p, MOTION_W, body + 2))
    out = progress_box(p, cols, bar_h, with_job) + beside(*boxes)
    if not with_motion:
        out.append(footer(p, cols))
    return out


def small(p, cols, rows):
    """Plain lines for panes too small for panels."""
    word, code = state_of(p)
    lines = [f"{c(TITLE, p.name)} {c(code, word)}"]
    if p.live():
        progress, elapsed, expected, _ = p.estimate()
        left = f"  ~{fmt(expected - elapsed)} left" if expected and elapsed and expected > elapsed else ""
        lines[0] += f"  {progress * 100:.0f}%{left}"
        lines.append(bar(progress, cols, GREEN))
    temps = []
    for t in p.temps:
        v, tgt, _ = p.temp(t)
        temps.append(f"{label(NAMES.get(t) or t.split(' ', 1)[-1].removesuffix('_temp'))} {v:.0f}"
                     + (f"/{tgt:.0f}" if tgt else ""))
    lines.append("  ".join(temps))
    return [pad(ln, cols) for ln in lines[:rows]]


# ---- the loop ----

def target(t):
    return moonraker.match(t) or moonraker.match(f"print:{t}")


def run(argv=None):
    ap = argparse.ArgumentParser(prog="pwatch", description=(
        "A live panel for one Moonraker printer, sized for a small pane (9 to 12 rows). "
        "q or ctrl+c quits."))
    ap.add_argument("printer", help="HOST[:PORT], print:HOST[:PORT] or http://HOST[:PORT] (port 7125 by default)")
    ap.add_argument("--every", type=float, default=2, metavar="SEC", help="seconds between polls (default 2)")
    ap.add_argument("--sensor", action="append", default=[], metavar="NAME",
                    help="also show temperature_sensor NAME (chamber sensors are shown anyway)")
    ap.add_argument("--once", action="store_true", help="print one frame and exit (also when not on a terminal)")
    a = ap.parse_args(argv)
    base = target(a.printer)
    if not base:
        ap.error(f"not a printer address: {a.printer}")
    p = Printer(base, a.sensor)

    def poll():
        try:
            p.poll()
        except (ApiError, OSError, ValueError) as e:
            p.error = str(e).split(": ", 1)[-1] if isinstance(e, ApiError) else repr(e)

    if a.once or not sys.stdout.isatty():
        poll()
        size = shutil.get_terminal_size((100, 12))
        print("\n".join(frame(p, size.columns, size.lines)))
        return 1 if p.error else 0

    resized = threading.Event()
    signal.signal(signal.SIGWINCH, lambda *_: resized.set())
    fd = sys.stdin.fileno()
    saved = termios.tcgetattr(fd) if sys.stdin.isatty() else None
    out = sys.stdout
    out.write("\033[?1049h\033[?25l\033[?7l")  # alternate screen, no cursor, no line wrap
    try:
        if saved:
            tty.setcbreak(fd)
        due = 0.0
        while True:
            if time.monotonic() >= due:
                due = time.monotonic() + a.every
                poll()
                resized.set()
            if resized.is_set():
                resized.clear()
                size = shutil.get_terminal_size()
                # Erase only after short lines and below the last one: with the cursor parked
                # on the last column of a full line, an erase takes that column's character too.
                lines = [ln + ("\033[K" if width(ln) < size.columns else "")
                         for ln in frame(p, size.columns, size.lines)]
                out.write("\033[H" + "\n".join(lines) + ("\n\033[J" if len(lines) < size.lines else ""))
                out.flush()
            if saved and select.select([fd], [], [], 0.2)[0]:
                if os.read(fd, 32).strip().lower().startswith(b"q"):
                    return 0
            elif not saved:
                time.sleep(0.2)
    except KeyboardInterrupt:
        return 0
    finally:
        if saved:
            termios.tcsetattr(fd, termios.TCSADRAIN, saved)
        out.write("\033[?7h\033[?25h\033[?1049l")
        out.flush()


if __name__ == "__main__":
    sys.exit(run())
