"""The README's screenshots: canned items drawn by the real `--panel` code, in color, as one
HTML page per screen (a Nord-palette terminal, JetBrains Mono). Block and box characters are
drawn as CSS cells the way a terminal draws them itself, not from the font, whose glyphs leave
seams and gaps in a browser. Render each page's `#term` element to PNG at 2x with any
headless browser, into docs/ beside this file. At 15px a JetBrains Mono cell is 9px wide, so
every cell edge falls on a whole pixel.

    python3 docs/screens.py /tmp/eta-screens    # writes panel.html, panel-several.html, pwatch.html

Rerun after a change to how panels look, so the README shows current output.
"""

import html
import math
import re
import sys
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from eta import cli, core, printwatch  # noqa: E402
from eta.core import Item, Opts  # noqa: E402

COLS = 100
BG, FG = "#242933", "#d8dee9"
PALETTE = ["#3b4252", "#bf616a", "#a3be8c", "#ebcb8b", "#81a1c1", "#b48ead", "#88c0d0", "#e5e9f0",
           "#4c566a", "#bf616a", "#a3be8c", "#ebcb8b", "#81a1c1", "#b48ead", "#8fbcbb", "#eceff4"]
SGR = re.compile(r"\033\[([\d;]*)m")
# A cell is 9 x 20 px (see `page`). In eta's screens bars fill 14 of its 20 px (`inset`), so
# bars on rows one above the other stay apart. pwatch's graphs and two-row bar need the whole
# cell, as a terminal draws them. Box lines are borders of positioned boxes (a 1px-wide
# gradient tile can go undrawn): verticals at x 4, horizontals at y 9.
SOLID = "linear-gradient(currentColor,currentColor)"
LOWER = "▁▂▃▄▅▆▇"  # lower eighths, pwatch's graphs


def fill(ch, inset, bg):
    """A block character's CSS, or None for any other character. bg colors the part of a
    left-eighth cell the bar doesn't cover (pwatch draws its bar's tip on the track color)."""
    size = " center/100% 14px no-repeat" if inset else ""
    if ch == "█":
        return f"background:{SOLID}{size}"
    if ch == "░":
        return f"background:{SOLID}{size};opacity:.22"
    if ch in core.EIGHTHS:
        n = core.EIGHTHS.index(ch) + 1
        return f"background:linear-gradient(to right,currentColor {n * 12.5}%,{bg or 'transparent'} 0){size}"
    if ch in LOWER:
        return f"background:linear-gradient(to top,currentColor {(LOWER.index(ch) + 1) * 12.5}%,transparent 0)"
    return None
UP = "left:4px;top:0;bottom:0;border-width:0 0 0 1px"
ACROSS = "left:0;right:0;top:9px;border-width:1px 0 0"
BOX = {"─": [ACROSS], "│": [UP],
       "├": [UP, "left:4px;right:0;top:9px;border-width:1px 0 0"],
       "┤": [UP, "left:0;right:4px;top:9px;border-width:1px 0 0"],
       "╭": ["left:4px;right:0;top:9px;bottom:0;border-width:1px 0 0 1px;border-top-left-radius:6px"],
       "╮": ["left:0;right:4px;top:9px;bottom:0;border-width:1px 1px 0 0;border-top-right-radius:6px"],
       "╰": ["left:4px;right:0;top:0;bottom:10px;border-width:0 0 1px 1px;border-bottom-left-radius:6px"],
       "╯": ["left:0;right:4px;top:0;bottom:10px;border-width:0 1px 1px 0;border-bottom-right-radius:6px"]}


def cells(text, inset, bg=None):
    """text as HTML, block and box characters as drawn cells."""
    out = []
    for ch in text:
        if style := fill(ch, inset, bg):
            out.append(f'<i style="{style}"></i>')
        elif ch in BOX:
            out.append("<i>" + "".join(f'<b style="{s}"></b>' for s in BOX[ch]) + "</i>")
        else:
            out.append(html.escape(ch))
    return "".join(out)


def screens():
    now = time.time()
    pr = ("owner/repo#243", [
        Item("build (linux)", "running", started=now - 540, samples=[1020] * 3),
        Item("unit tests", "running", started=now - 60, samples=[240] * 5),
        Item("e2e", "running", started=now - 1440, samples=[1200] * 2),
        Item("lint", "queued", samples=[360] * 3),
        Item("dev - preview deployment", "waiting", started=now - 120, note="waiting for approval",
             url="https://github.com/owner/repo/actions/runs/123"),
        Item("visual-regression", "done", started=now - 700, finished=now - 220, result="success",
             samples=[480] * 4),
    ])
    printer = ("printer", [Item("printer ninja-lock_PLA", "running", started=now - 2400, expected=6900, progress=0.32,
                                elapsed=2200, basis="slicer 1h55m × 1.13 from 20 prints")])
    ui = ("acme/ui#7", [Item("test", "done", started=now - 900, finished=now - 100, result="success", samples=[700] * 3)])
    panel = {name: core.panel(cli.sections(entries, Opts(), {}), True, COLS, "14:02:11")
             for name, entries in (("panel", [("a", pr)]), ("panel-several", [("a", pr), ("b", printer), ("c", ui)]))}
    return panel | {"pwatch": pwatch_frame()}


def pwatch_frame():
    """pwatch's frame for a canned printer halfway through a print, 150 x 9 like its README
    example: what a live poll would have filled in, set by hand."""
    p = printwatch.Printer.__new__(printwatch.Printer)
    polled = datetime.now().replace(hour=21, minute=19, second=8, microsecond=0).timestamp()
    p.name, p.extra, p.ready, p.error, p.polled, p.key, p.file = "printer", set(), True, None, polled, None, None
    p.temps = ["extruder", "heater_bed", "temperature_sensor chamber"]
    p.area = math.pi * 1.75 ** 2 / 4
    p.jobs, p.layers = [], {}
    p.meta = {"estimated_time": 6900, "object_height": 16.0, "filament_total": 16100.0,
              "filament_weight_total": 48.0, "layer_count": 80}
    # The last 20 minutes, 1 s apart: nozzle and bed holding, the chamber still warming up.
    def series(f):
        return deque((polled - 1199 + s, f(s)) for s in range(1200))
    p.hist = {"extruder": series(lambda s: 245 + 0.4 * math.sin(s / 37) + 0.25 * math.sin(s / 11)),
              "heater_bed": series(lambda s: 100 + 0.3 * math.sin(s / 53)),
              "temperature_sensor chamber": series(lambda s: 48.3 - 9 * math.exp(-s / 420))}
    p.st = {
        "webhooks": {"state": "ready", "state_message": ""},
        "print_stats": {"filename": "ninja-lock_PLA_1h55m.gcode", "state": "printing", "print_duration": 3000,
                        "total_duration": 3200, "filament_used": 7300.0,
                        "info": {"current_layer": 37, "total_layer": 80}},
        "virtual_sdcard": {"progress": 0.45, "file_position": 0},
        "display_status": {"progress": 0.45},
        "toolhead": {"homed_axes": "xyz", "position": [120.0, 95.0, 7.4, 0.0]},
        "extruder": {"temperature": p.hist["extruder"][-1][1], "target": 245.0, "pressure_advance": 0.02},
        "heater_bed": {"temperature": p.hist["heater_bed"][-1][1], "target": 100.0},
        "temperature_sensor chamber": {"temperature": p.hist["temperature_sensor chamber"][-1][1]},
        "fan": {"speed": 0.82},
        "gcode_move": {"speed_factor": 1.0, "extrude_factor": 1.0, "homing_origin": [0.0, 0.0, 0.0, 0.0],
                       "gcode_position": [120.0, 95.0, 7.4, 0.0]},
        "motion_report": {"live_velocity": 142.0, "live_extruder_velocity": 9.9 / p.area},
        "stepper_enable": {"steppers": {"stepper_x": True}},
    }
    # Color on whatever NO_COLOR says where this runs, and "done HH:MM" from the canned clock.
    with mock.patch.object(printwatch, "COLOR", True), mock.patch.object(printwatch.time, "time", lambda: polled):
        return printwatch.frame(p, 150, 9)


def color256(n):
    if n < 16:
        return PALETTE[n]
    if n >= 232:
        v = 8 + 10 * (n - 232)
        return f"#{v:02x}{v:02x}{v:02x}"
    n -= 16
    steps = [0, 95, 135, 175, 215, 255]
    return "#" + "".join(f"{steps[c]:02x}" for c in (n // 36, n // 6 % 6, n % 6))


def to_html(line, inset):
    """One painted line as spans: the SGR codes eta and pwatch use (bold, dim, underline,
    reverse, the 16 colors, 256 and truecolor foregrounds and backgrounds)."""
    out, st = [], {}
    for i, part in enumerate(SGR.split(line)):
        if i % 2:  # an SGR's parameters
            codes = [int(c) for c in part.split(";") if c] or [0]
            while codes:
                c = codes.pop(0)
                if c == 0:
                    st = {}
                elif c in (1, 2, 4, 7):
                    st[c] = True
                elif 30 <= c <= 37:
                    st["fg"] = PALETTE[c - 30]
                elif c in (38, 48):
                    key = "fg" if c == 38 else "bg"
                    if codes[0] == 5:
                        st[key] = color256(codes[1])
                        codes = codes[2:]
                    else:
                        st[key] = "#" + "".join(f"{v:02x}" for v in codes[1:4])
                        codes = codes[4:]
            continue
        if not part:
            continue
        fg, bg = st.get("fg", FG), st.get("bg")
        if st.get(7):
            fg, bg = bg or BG, fg
        cell_bg = None
        if bg and all(fill(ch, inset, None) for ch in part):  # a bar's tip on its track: the cell draws it
            cell_bg, bg = bg, None
        css = [f"color:{fg}"] + ([f"background:{bg}"] if bg else []) + (["font-weight:bold"] if st.get(1) else [])
        css += (["opacity:.55"] if st.get(2) else []) + (["text-decoration:underline"] if st.get(4) else [])
        out.append(f'<span style="{";".join(css)}">{cells(part, inset, cell_bg)}</span>')
    return "".join(out)


def page(lines, inset=True):
    body = "".join(f"<div>{to_html(ln, inset)}</div>" for ln in lines)
    return f"""<!doctype html><meta charset="utf-8"><style>
body {{ margin: 0; background: transparent; }}
#term {{ display: inline-block; background: {BG}; color: {FG}; padding: 14px 18px; border-radius: 10px;
  font: 15px/20px 'JetBrainsMono Nerd Font Mono', 'JetBrains Mono', monospace; white-space: pre; }}
#term div {{ height: 20px; }}
#term i {{ display: inline-block; position: relative; width: 9px; height: 20px; vertical-align: top; }}
#term b {{ position: absolute; border: solid currentColor; }}
</style><div id="term">{body}</div>
"""


def main(argv):
    out = Path(argv[0] if argv else ".")
    out.mkdir(parents=True, exist_ok=True)
    for name, lines in screens().items():
        (out / f"{name}.html").write_text(page(lines, inset=name != "pwatch"))
        print(out / f"{name}.html")


if __name__ == "__main__":
    main(sys.argv[1:])
