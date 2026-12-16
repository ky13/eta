# Writing a source or plugin

## The one idea

**Time left = expected total of this thing, minus how far along it is.** The expected total is the median of the same thing's past successful runs, or whatever better number a source has (a slicer estimate corrected by history). Sources fetch "what's in flight" and "what it took before". The core turns that into rows.

```mermaid
flowchart LR
  T[target] --> M{first source whose match accepts it}
  M --> S[source.items: label + Items]
  S --> F[core: hide finished unless --all]
  F --> D[describe: estimate + text]
  D --> R[render: bar + aligned rows]
```

## Sources

A source is a Python module with three names:

```python
USAGE = "  thing:NAME   what it shows"        # lines for --help

def match(target: str):                       # the exact string the user typed
    """A ref for items(), or None if this target isn't yours."""

def items(ref, opts) -> tuple[str, list[Item]]:
    """A label for the "nothing in flight" line, and the items, finished ones included.
    opts.all and opts.steps are there to skip expensive fetches for rows that won't print."""
```

`match` sees the whole target, prefix included, so a source owns its own syntax. The first source that matches wins: plugins first (sorted by file name), then `github`, `moonraker`, `pulumi`. Pulumi is last because its `a/b/c` shape matches almost anything. Prefer a `scheme:` prefix for new sources so shapes can't collide.

`Item` (`eta/core.py`) is the whole contract:

| Field | Meaning |
|---|---|
| `name`, `state` | `state` is `queued`, `running`, `waiting`, `paused` or `done`. The source maps its own vocabulary. |
| `started`, `finished` | Epoch seconds. A running item without `started` shows as queued. |
| `result`, `ok` | For `done`: the word shown (`success`, `cancelled`) and green or red. |
| `samples` | Past durations of the same thing. The expected total is their median. |
| `expected` | The expected total when the source knows better than a median. |
| `basis` | Replaces `median 17m, n=3` in the text, to say where `expected` came from. |
| `progress` | 0 to 1, measured by the source. The bar shows it and time left is `expected × (1 − progress)`, or the pace so far when there is no expected total. |
| `elapsed` | Replaces `now − started`, for clocks that skip pauses. |
| `note` | Text for `waiting` and `paused` rows; on a `queued` row it follows "queued, " (the Pulumi queue ahead). |
| `children` | Rows always shown under the item. |
| `expand` | A function returning the full child list, called only with `--steps`. |
| `history` | Done and listed only for context (a stack's past deployments, a printer's past prints). Its failure isn't a current one: shown and counted only if seen in flight, or with `--all`. |
| `queued`, `queue_samples` | When a queued item entered a queue it can hang in (a CI job waiting for a runner), and past waits in that queue. Set them only where a long wait is a fault; `core.stuck` then applies to the wait. |
| `wait` | Seconds until a queued item is expected to start (the queue ahead of it). Its time left is `wait` plus the expected total. |
| `url` | The page to act on the item, shown on a line under it while it's `waiting`. |

`core.with_pending(children, hist, live)` adds children the history knows but the source hasn't listed yet as `queued`, so a live job shows its whole remaining shape. `core.cached(key, fetch)` keeps a fetch for an hour in `core.CACHE` (`~/.cache/eta/`). A record that exists nowhere else, such as a history no API keeps, goes in `core.STATE` (`~/.local/state/eta/`) instead, since a cache is safe to wipe. `core.save_json(path, data)` writes either one safely: plain `eta` and an eta pane's `eta` often run at the same time. `core.http_json(url, headers)` raises `ApiError`, which prints as a per-target error.

### Plugins

Drop a module in `~/.config/eta/plugins/` and it loads on every run. `examples/plugins/download.py` is a complete one to copy from: `file:PATH:BYTES` follows a file growing toward a known size, such as a download. It claims its own target syntax in `match`, maps what it sees to `queued`, `running` and `done`, and keeps state between runs in `core.CACHE`, since a file's timestamps can't say when it started growing. With `progress` and no `samples`, the time left comes from the pace so far. Try it:

```sh
mkdir -p ~/.config/eta/plugins
ln -s "$PWD/examples/plugins/download.py" ~/.config/eta/plugins/
eta file:big.iso:4700000000
```

Plugins are where setup-specific sources belong: a private CI, an internal deploy tool, one team's script whose log lines mark its phases. A plugin can import anything from `eta.core` (`Item`, `cached`, `http_json`, `fmt`, `save_json`), and keeps records of its own in `core.STATE`, as the example does.

## One-file copy

For a machine without the repo or uv, pack eta into one file that runs like a script. Plugins in `~/.config/eta/plugins/` still load:

```sh
d=$(mktemp -d) && cp -r eta "$d" && python3 -m zipapp "$d" -m eta.cli:run -p '/usr/bin/env python3' -o eta.pyz
```

Or skip installing entirely: `python3 -m eta ...` from a clone.
