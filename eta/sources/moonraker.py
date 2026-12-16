"""3D prints on a Moonraker printer (Klipper, Kalico).

Progress is the slicer's own (M73, time-based), falling back to the share of the file read.
The expected total is, in order:
  1. the same file's past completed prints (a re-print of one G-code file runs to the second);
  2. the slicer's estimate times a correction ratio: the median of actual/estimate over the
     printer's last SAMPLES completed prints, handing over to this print's own pace by
     PACE_TRUSTED progress. How far off the slicer is varies by model (1.04 to 1.37 on one
     printer), and M73 progress is in slicer time, so the pace ratio settles early;
  3. no estimate in the file: the pace so far.
Times are print time as Klipper counts it: from the first extrusion, pauses excluded.
"""

import re
import statistics
import time
from urllib.parse import quote, urlparse

from ..core import SAMPLES, ApiError, Item, fmt, http_json

USAGE = """\
  print:HOST[:PORT], http://HOST[:PORT]   the print on a Moonraker printer (port 7125 by default)"""

LIVE = ("printing", "paused")
PACE_TRUSTED = 0.2


def match(t):
    m = re.fullmatch(r"(?:print:|(https?)://)([\w.-]+)(?::(\d+))?/?", t)
    return m and f"{m[1] or 'http'}://{m[2]}:{m[3] or 7125}"


def get(base, path):
    return http_json(f"{base}/{path}")["result"]


def stem(filename):
    return re.sub(r"\.gcode$", "", filename.rsplit("/", 1)[-1])


def estimate(est, filename, elapsed, progress, jobs):
    """(expected total or None, basis text) for the running print."""
    done = [j for j in jobs if j["status"] == "completed" and j.get("print_duration")]
    same = [j["print_duration"] for j in done if j["filename"] == filename][:SAMPLES]
    if same:
        med = statistics.median(same)
        return med, f"this file took {fmt(med)}, n={len(same)}"
    if not est:
        return None, None
    ratios = [j["print_duration"] / e for j in done
              if (e := (j.get("metadata") or {}).get("estimated_time"))][:SAMPLES]
    ratio = statistics.median(ratios) if ratios else 1.0
    basis = f"slicer {fmt(est)} × {ratio:.2f} from {len(ratios)} prints" if ratios else f"slicer {fmt(est)}"
    if progress > 0.02:
        pace = elapsed / (progress * est)
        w = min(1.0, progress / PACE_TRUSTED)
        ratio = w * pace + (1 - w) * ratio
        basis += f", × {ratio:.2f} with pace"
    return est * ratio, basis


def items(base, opts):
    host = urlparse(base).hostname
    name = host if host[0].isdigit() else host.split(".")[0]  # printer.lan -> printer
    st = get(base, "printer/objects/query?print_stats&virtual_sdcard&display_status")["status"]
    ps = st["print_stats"]
    out = []
    jobs = get(base, "server/history/list?limit=200&order=desc")["jobs"]
    if ps["state"] in LIVE:
        fn = ps["filename"]
        try:
            est = get(base, f"server/files/metadata?filename={quote(fn)}").get("estimated_time")
        except ApiError:  # file deleted or renamed since the print started
            est = None
        progress = st["display_status"]["progress"] or st["virtual_sdcard"]["progress"]
        elapsed = ps["print_duration"]
        expected, basis = estimate(est, fn, elapsed, progress, jobs)
        out.append(Item(f"{name} {stem(fn)}", "running" if ps["state"] == "printing" else "paused",
                        started=time.time() - ps["total_duration"], expected=expected, basis=basis,
                        progress=progress, elapsed=elapsed,
                        note=f"paused, {fmt(elapsed)} printed" if ps["state"] == "paused" else None))
    if opts.all or ps["state"] not in LIVE:  # idle: the last job, so --until-done can see how it ended
        for j in [j for j in jobs if j["status"] != "in_progress"][:5 if opts.all else 1]:
            est = (j.get("metadata") or {}).get("estimated_time")
            out.append(Item(f"{name} {stem(j['filename'])}", "done", j["start_time"], j["end_time"],
                            result=j["status"], ok=j["status"] == "completed",
                            basis=f"slicer {fmt(est)}" if est else "no estimate", history=True))
    return name, out
