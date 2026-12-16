"""The README's screenshots: canned items drawn by the real `--panel` code, in color, as one
HTML page per screen (a Nord-palette terminal, JetBrains Mono). Block and box characters are
drawn as CSS cells the way a terminal draws them itself, not from the font, whose glyphs leave
seams and gaps in a browser. Render each page's `#term` element to PNG at 2x with any
headless browser, into docs/ beside this file. At 15px a JetBrains Mono cell is 9px wide, so
every cell edge falls on a whole pixel.

    python3 docs/screens.py /tmp/eta-screens    # writes panel.html, panel-several.html

Rerun after a change to how panels look, so the README shows current output.
"""

import html
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from eta import cli, core  # noqa: E402
from eta.core import Item, Opts  # noqa: E402

COLS = 100
BG, FG = "#242933", "#d8dee9"
PALETTE = ["#3b4252", "#bf616a", "#a3be8c", "#ebcb8b", "#81a1c1", "#b48ead", "#88c0d0", "#e5e9f0",
           "#4c566a", "#bf616a", "#a3be8c", "#ebcb8b", "#81a1c1", "#b48ead", "#8fbcbb", "#eceff4"]
SGR = re.compile(r"\033\[([\d;]*)m")
# A cell is 9 x 20 px (see `page`). Bars fill 14 of its 20 px, so bars on rows one above the
# other stay apart. Box lines are borders of positioned boxes (a 1px-wide gradient tile can
# go undrawn): verticals at x 4, horizontals at y 9.
BAR = "center/100% 14px no-repeat"
FILL = {"█": f"background:linear-gradient(currentColor,currentColor) {BAR}",
        "░": f"background:linear-gradient(currentColor,currentColor) {BAR};opacity:.22"}
FILL.update({ch: f"background:linear-gradient(to right,currentColor {n * 12.5}%,transparent 0) {BAR}"
             for n, ch in enumerate(core.EIGHTHS, 1)})
UP = "left:4px;top:0;bottom:0;border-width:0 0 0 1px"
ACROSS = "left:0;right:0;top:9px;border-width:1px 0 0"
BOX = {"─": [ACROSS], "│": [UP],
       "├": [UP, "left:4px;right:0;top:9px;border-width:1px 0 0"],
       "┤": [UP, "left:0;right:4px;top:9px;border-width:1px 0 0"],
       "╭": ["left:4px;right:0;top:9px;bottom:0;border-width:1px 0 0 1px;border-top-left-radius:6px"],
       "╮": ["left:0;right:4px;top:9px;bottom:0;border-width:1px 1px 0 0;border-top-right-radius:6px"],
       "╰": ["left:4px;right:0;top:0;bottom:10px;border-width:0 0 1px 1px;border-bottom-left-radius:6px"],
       "╯": ["left:0;right:4px;top:0;bottom:10px;border-width:0 1px 1px 0;border-bottom-right-radius:6px"]}


def cells(text):
    """text as HTML, block and box characters as drawn cells."""
    out = []
    for ch in text:
        if ch in FILL:
            out.append(f'<i style="{FILL[ch]}"></i>')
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
        Item("visual-regression", "done", started=now - 700, finished=now - 220, result="failure", ok=False,
             samples=[480] * 4),
    ])
    printer = ("printer", [Item("printer ninja-lock_PLA", "running", started=now - 2400, expected=6900, progress=0.32,
                                elapsed=2200, basis="slicer 1h55m × 1.13 from 20 prints")])
    ui = ("acme/ui#7", [Item("test", "done", started=now - 900, finished=now - 100, result="success", samples=[700] * 3)])
    return {"panel": [("a", pr)], "panel-several": [("a", pr), ("b", printer), ("c", ui)]}


def color256(n):
    if n < 16:
        return PALETTE[n]
    if n >= 232:
        v = 8 + 10 * (n - 232)
        return f"#{v:02x}{v:02x}{v:02x}"
    n -= 16
    steps = [0, 95, 135, 175, 215, 255]
    return "#" + "".join(f"{steps[c]:02x}" for c in (n // 36, n // 6 % 6, n % 6))


def to_html(line):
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
        css = [f"color:{fg}"] + ([f"background:{bg}"] if bg else []) + (["font-weight:bold"] if st.get(1) else [])
        css += (["opacity:.55"] if st.get(2) else []) + (["text-decoration:underline"] if st.get(4) else [])
        out.append(f'<span style="{";".join(css)}">{cells(part)}</span>')
    return "".join(out)


def page(lines):
    body = "".join(f"<div>{to_html(ln)}</div>" for ln in lines)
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
    for name, entries in screens().items():
        lines = core.panel(cli.sections(entries, Opts(), {}), True, COLS, "14:02:11")
        (out / f"{name}.html").write_text(page(lines))
        print(out / f"{name}.html")


if __name__ == "__main__":
    main(sys.argv[1:])
