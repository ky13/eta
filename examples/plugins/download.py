"""An example eta plugin: a file growing toward a known size, such as a download.

    eta file:PATH:BYTES

To use it, link it into eta's plugin folder:

    mkdir -p ~/.config/eta/plugins
    ln -s "$PWD/examples/plugins/download.py" ~/.config/eta/plugins/

It shows the three things most plugins need: `match` claiming its own target syntax, `items`
mapping what it sees to eta's states, and a record of its own kept between runs. A file's
timestamps can't say when it started growing, so the first run that sees it notes the time
and size, and later runs work out the pace from there. That record exists nowhere else, so
it goes in `core.STATE` (kept), not `core.CACHE` (safe to wipe), written with
`core.save_json` so two eta processes at once can't leave half a file.
"""

import json
import os
import re
import time

from eta import core
from eta.core import Item

USAGE = "  file:PATH:BYTES          a file growing toward a known size (a download)"
SEEN = core.STATE / "download-seen.json"


def match(target):
    m = re.fullmatch(r"file:(.+):(\d+)", target)
    return m and (os.path.abspath(os.path.expanduser(m[1])), int(m[2]))


def first_seen(path, size):
    """(time, size) when a run first saw this file, noted now if never seen."""
    seen = json.loads(SEEN.read_text()) if SEEN.exists() else {}
    if path not in seen or seen[path][1] > size:  # new, or started over
        seen[path] = [time.time(), size]
        core.save_json(SEEN, seen)
    return seen[path]


def items(ref, opts):
    path, total = ref
    name = os.path.basename(path)  # the label too, so rows don't repeat it
    if not os.path.exists(path):
        return name, [Item(name, "queued", note="no file yet")]
    st = os.stat(path)
    t0, size0 = first_seen(path, st.st_size)
    if st.st_size >= total:
        return name, [Item(name, "done", started=t0, finished=st.st_mtime, result="complete",
                           basis=f"{total:,} bytes")]
    now = time.time()
    rate = (st.st_size - size0) / (now - t0) if now > t0 else 0
    if rate <= 0:  # first sight, or stalled: running, time left unknown
        return name, [Item(name, "running", started=t0, basis="measuring pace")]
    # Started when the file would have begun at this pace, so eta's own pace estimate
    # (elapsed x what's left / what's done) gives the time left.
    return name, [Item(name, "running", started=now - st.st_size / rate, progress=st.st_size / total,
                       basis="from pace")]
