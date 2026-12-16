# eta

Time left for things in flight, estimated from how long the same thing took before. CI jobs, deployments, 3D prints, and anything a plugin can describe.

A personal tool, shared as is: issues and pull requests are welcome, nothing is promised.

![eta-pane showing a PR's checks: running, over, queued, waiting for approval with its link, and failed](docs/panel.png)

That's a PR's checks as `eta-pane` shows them (see "In a pane"). Plain `eta` on a terminal prints the same rows without the box ("On a terminal"), and piped output is plain sentences that say what each estimate rests on.

```sh
eta owner/repo#N             # checks on a PR's head commit (gh:owner/repo#N, PR URLs)
eta owner/repo/runs/ID       # jobs of one Actions run (run URLs)
eta org/project/stack        # Pulumi Deployments of a stack (pulumi:..., app.pulumi.com URLs)
eta org/project/stack#N      # one deployment, with the queue ahead (…/deployments/N URLs)
eta print:HOST[:PORT]        # the print on a Moonraker printer (http://HOST[:PORT])
--all      # include finished items, with how long they took
--steps    # a tree of steps under each item
--refresh  # ignore cached history
--watch    # redraw in place every 10 s (--watch=N for every N) until ctrl+c
--until-done    # watch until what was in flight has finished, print a summary, exit 0 or 1
--notify CMD    # --until-done, then run CMD with the summary as its last argument
--panel    # on a terminal, the bordered box above (eta-pane passes it)
```

Several targets per call. Python 3.11+, stdlib only. Read-only everywhere: GET requests, nothing triggered, approved, paused or cancelled. Per source: GitHub needs `gh` logged in, Pulumi needs `curl` and a token in `~/.pulumi/credentials.json` (sent on curl's stdin, never argv), Moonraker needs network reach to the printer's API.

## On a terminal

On a terminal, rows are glyphs and numbers: state glyph, name, a block bar, then percent, a time left or over, and elapsed of ~expected, each number beside the word that says what it is, colored by state unless `NO_COLOR` is set:

```text
✗ owner/repo#243              █████████████████████▍░░░░░░░░░░░░░░░░░   55%     6m left   7m of ~13m  ✓1  ✗1  ●6  ⚠1
├ ● build (windows)           ████████████████████████████▍░░░░░░░░░░   73%    <1m left   3m of ~4m
├ ● unit tests                ███░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░    8%     4m left  22s of ~4m
├ ● e2e                       ███████████████████████████████████████  140%     2m over   7m of ~5m
├ ○ lint                      ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░           6m left         ~6m
├ ! dev - preview deployment  ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░                                 waiting for approval
├ ✗ visual-regression         ███████████████████████████████████████           8m took         ~8m   failure
├ ⚠ docs                      ███████████████████████████████████████  482%    32m over  40m of ~8m
└ ● package                   ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░            ? left   3m of ?
```

The bar's empty part is a shaded track: a faint shade of the row's color while it runs, dim otherwise. A finished row is dim; a queued one stays at normal brightness, so waiting its turn doesn't read as paused. `●` running (cyan, yellow once over its median), `○` queued, `!` waiting for approval (bold), `⏸` paused (a Pulumi stack's deployment queue, a print), `⚠` stuck, `✓` done, `✗` failed. A target leads with a header row (the bar and numbers of its slowest item, then counts) unless it has exactly one row to show; that row then carries the target's label in front of its name, `owner/repo › Deploy #812 › deploy / deploy` (an Actions run is labeled with its workflow and run number, as GitHub shows it). Names are cut to the terminal's width, then the bar shortened, so the numbers stay on screen.

A row waiting for approval has the page to approve it on the line under it, uncut so the terminal can open it. For an Actions job that's its run's page, where GitHub's "Review deployments" is; several jobs waiting on one run share one link.

The numbers carry their own labels: the percent of the expected total; a time that is `left`, `over` (past the expected total), `took` (finished) or `wait` (a job stuck in its queue); and elapsed `of` ~expected, where `~` marks the estimate: the median of past runs, or what the source knows better. A queued or finished row has only the expected total there, and `?` stands for an estimate there's no history for. After them, dim, comes what a source says about its estimate when it isn't a plain median (`median 33m of failed runs, n=17`, a slicer's figure) or a queued item's note (`6 ahead, starts in ~1h28m, done in ~1h45m`).

Piped, rows are plain text that says what each estimate rests on:

```text
build (linux)            ▕██████████▌░░░░░░░░░▏  53%  ~8m left (median 17m, n=3)
  ├ Checkout             ▕████████████████████▏       success in 10s (median 10s, n=3)
  ├ Compile              ▕█████████████████▍░░▏  87%  ~1m left (median 10m, n=2)
  └ Test                 ▕░░░░░░░░░░░░░░░░░░░░▏       queued (median 5m, n=2)
e2e                      ▕████████████████████▏ 122%  over median by 4m (median 20m, n=2)
acme/app/dev #42 update  ▕░░░░░░░░░░░░░░░░░░░░▏       waiting for approval
printer ninja-lock_PLA   ▕██████▍░░░░░░░░░░░░░▏  32%  ~1h44m left (slicer 1h55m × 1.13 from 20 prints, × 1.33 with pace)
```

`--watch` and `--until-done` draw on the alternate screen. A frame taller than the terminal scrolls: the wheel (terminals send it as arrow keys there), arrows, `j`/`k`, page up/down, `g`/`G`. A mark after the last row on screen counts the rows out of view, `↑2 ↓5`, in the color of the worst of them (red for a failure). On the way out the last frame is printed to the normal screen, the summary under it. Keys are read only while eta is the terminal's foreground process.

## Several targets

With two or more targets, each gets a header row. The header carries the bar and time left of its slowest item in flight (while that one is still queued, the bar is the time since the target's first start against the time left), then counts: `✓` succeeded and `✗` failed (of the items seen in flight while watching), `●` in flight, `⚠` stuck. Piped, a target's items hang under its header as a tree:

```text
acme/app#1197                       ▕████████████▍░░░░░░░▏  62%  ~13m left  ✓1 ●2
├ Python 3.10 on macos-latest       ▕█████████░░░░░░░░░░░▏  45%  ~12m left (median 22m, n=20)
└ Python 3.10 on windows-latest     ▕████████████▍░░░░░░░▏  62%  ~13m left (median 35m, n=20)
acme/ui#124                         ▕████████████████████▏       done  ✓1 ✗1
└ visual-regression                 ▕████████████████████▏       failure in 13m (no history)
```

On a terminal each target is one row, plus rows for its failed, stuck, waiting and paused items (`--all` or `--steps` brings the whole tree back). Targets in flight come first, then failed ones, then the rest, each group in the order given, and labels drop the leading path they all share:

```text
● test-harness#1197    ████████████████████████▊░░░░░░░░░░░░░░░   62%    13m left  22m of ~35m  ✓1  ●2
✗ design-system#124    ████████████████████████████████████████          13m took               ✓1  ✗1
└ ✗ visual-regression  ████████████████████████████████████████          13m took               failure
```

A failed item stays in the frame as a red row and counts as `✗`, whether or not the watch saw it run: anything the target lists now counts, except items a source marks `history` (a stack's past deployments, past prints), which count only if seen in flight.

**Stuck:** a running item past 3× its expected total and more than 10 minutes over it shows `stuck? over median by …` (on a terminal `⚠` in magenta with its numbers, `482%  32m over  40m of ~8m`), and counts as `⚠` in its header. It's likely waiting on something that won't come (a runner, an approval). It still counts as in flight, so `--until-done` keeps waiting for it. A stuck Actions job gets its first unfinished step as a child row, where it hangs; if every step has finished, it's done instead, `success (GitHub hasn't finalized)`. A queued Actions job is stuck by the same test against its usual wait for a runner, or after 30 minutes with no queue history: `stuck? queued 58m (no queue history)`, on a terminal `58m wait  ?` (a `runs-on` label no runner has). Pulumi deployment queues are left alone, since they can rightly wait for hours.

## Ping when done

`--until-done` watches (every 10 s, or `--watch=N`) until everything it saw in flight has finished, prints a one-line summary and exits 0 if all of it succeeded, 1 if anything failed or vanished, 130 on ctrl+c. Started before anything is in flight (ahead of a push, between prints) it waits for something to start. It judges what it saw in flight plus each target's current failures (see "Several targets"): a check that had already failed when the watch began fails it too, so the exit code matches the red rows on screen. Past items a source marks `history` count only if seen in flight.

`--notify CMD` adds a command run at the end, whatever the result, with the summary appended as its last argument and `ETA_RESULT=ok` or `fail` in its environment:

```sh
eta --notify "osascript -e 'on run a' -e 'display notification (item 1 of a) with title \"eta\"' -e 'end run'" owner/repo#123   # macOS
```

Summaries look like `cli/cli#15239: 9 of 10 succeeded, failed: lint` or, for a single item, `printer ninja-lock_PLA: completed in 2h41m (slicer 1h55m)`.

## In a pane (eta-pane)

`eta-pane <targets and flags>` runs `eta --until-done --panel` in a pane split above the current one, for agent sessions that wait on CI or a print: the agent keeps working while the wait stays on screen. It works only inside Rex (superlogical.com) (`REX_BLOCK` set) or the Herdr app (`HC_TERMINAL_ID` set), and needs `jq`.

- Keeps focus where it was, and replaces the tab's earlier eta pane, so rerun it when the targets change.
- Sized once to eta's first frame, 2 to 10 rows (`ETA_PANE_MIN`, `ETA_PANE_MAX`); after that the size is yours to change by hand. A taller frame scrolls inside the pane.
- Redraws every 30 s unless the args pass `--watch=N`. Once the wait is over, the last frame and the summary stay up for 10 minutes (`ETA_PANE_LINGER` seconds), then the pane closes. `eta-pane --close` closes it now.

The script is `eta/pane.sh`; its header has the pane mechanics.

`--panel` draws the frame as one rounded box in pwatch's style, a section per target:

![eta-pane with three targets: a PR with a failure and an approval wait, a print, and a finished PR](docs/panel-several.png)

- The edge above a section has the target's state glyph, its label, and its counts when it has more than one row. The top edge ends in the time of the last fetch.
- Inside are the rows a terminal shows, names without the label in front (`ninja-lock_PLA`, not `printer ninja-lock_PLA`), their columns lined up across sections. An `all` row (the header row's bar and numbers) leads unless the target has exactly one row to show; a target with exactly one shows it even among several. A target with nothing in flight shows its one finished item, or `nothing in flight`.
- A target that failed to load is a red section with the error. The scroll mark sits on the right border.
- Borders and titles use pwatch's colors (Textual's default theme). Piped output ignores `--panel`.
- The screenshots come from `docs/screens.py`, which draws canned items with the real panel code. Rerun it after a change to how panels look.

## A printer panel: `pwatch`

`pwatch PRINTER` (`HOST[:PORT]`, `print:HOST` or a URL, port 7125 by default) is one Moonraker printer as a live panel for a small pane, made for 9 to 12 rows. It polls every 2 s (`--every N`), one GET each time, and `q` or ctrl+c quits.

```text
╭─ printer ● printing  ninja-lock_PLA_1h55m ────────────────────────────────────────────────────────────────────────────────────────────── 21:19:08 ─╮
│ ███████████████████████████████████████████████████████████▍░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  45.0%        │
│ ███████████████████████████████████████████████████████████▍░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  ~1h01m left  │
╰────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────╯
╭─ job ────────────────────────────────╮╭─ nozzle 260°→220 ─────╮╭─ bed 110°→55 ─────────╮╭─ chamber 50° ──────────╮╭─ motion ───── z-offset +0.000 ─╮
│ layer 37 / 80 · Z 7.40 / 16.00       ││ ███▇▃        ▂▇██████ ││ ███▆▃▂      ▁████████ ││                  ▁▁▁▃▅ ││ fan 82%        speed 100%      │
│ printed 50m · done 22:20             ││ ██████▆▅▃▂▂▁▅████████ ││ ███████▆▄▃▂▁█████████ ││ ▄▅▆▇███▇▇██▇▇▆▇███████ ││ 142 mm/s       flow 100%       │
│ filament 7.3 / 16.1 m · 22 / 48 g    ││ 71–260°        20 min ││ 80–110°        20 min ││ 47–50°          20 min ││ 9.9 mm³/s      PA 0.020        │
╰──────────────────────────────────────╯╰───────────────────────╯╰───────────────────────╯╰────────────────────────╯╰────────────────────────────────╯
```

- **Panels:** rounded boxes with their title in the top edge, in the style of Textual apps. On top, a two-row progress bar with percent and time left. Under it the job panel (layer, Z, when it'll be done, filament), one panel per temperature, and the motion panel (fan, speed, volumetric flow, speed and flow factors in yellow when not 100%, pressure advance, the live Z offset in the title). From 146 columns all of them fit; from 114 the motion panel moves to a footer line; narrower, the job panel goes too and the layer joins the bar. Taller panes get taller bars and graphs, shorter ones thinner, and below 6 rows or 40 columns it's plain lines.
- **Time left** is the Moonraker source's estimate, so it matches `eta print:HOST`. Before the first extrusion the header says `preparing` and the bar says how long the print should take once it starts.
- **Layer** comes from the G-code's own markers (`;LAYER_CHANGE`, Cura's `;LAYER:`), read once per file in the background and matched to Klipper's file position, because Orca's G-code doesn't send layer numbers. Klipper's count wins when `SET_PRINT_STATS_INFO` provides one.
- **Temperatures:** extruder, bed and any `temperature_sensor` named for a chamber (`--sensor NAME` adds others), each with a graph of the last 20 minutes (8 steps a row, starting from Moonraker's temperature store) and its range under it. A heater on its way to target shows the time left to reach it in the panel's edge, anything else its trend in °/min once it moves 0.3° a minute or more.
- **Idle:** the last job and how it ended, and a toolhead panel: homed axes and position, or `not homed · motors off` (after a Klipper restart, `SAVE_CONFIG` included). The header says `heating` or `holding` while any heater has a target.
- `--once`, or output that isn't a terminal, prints one frame and exits.

`contrib/pwatch-pane PRINTER` (Rex) opens `pwatch` in a pane above the one it's run from: 9 rows when the motion panel fits, 10 when it moves to the footer (`PWATCH_PANE_ROWS` picks another height). Focus stays put, a second call in the same window replaces the first, and `q` in the pane or `pwatch-pane --close` closes it. Rex sizes a pane only while a client shows its window, so a pane opened from a tab nobody is looking at can be a row or two off, and the row count allows for Rex Ox's pane headers.

## Install

Python 3.11+, stdlib only. With [uv](https://docs.astral.sh/uv/):

```sh
uv tool install git+https://github.com/ky13/eta   # `eta`, `eta-pane` and `pwatch` on PATH
uv tool upgrade eta                                # later, to update
```

From a clone, `uv tool install --editable .` makes edits take effect at once, and `python3 -m eta ...` runs it with no install at all.

### For coding agents

`skills/eta/` is an agent skill: it has a session report `eta` output instead of guessing a finish time, block with `--until-done` instead of a sleep-and-poll loop, and open `eta-pane` when a wait starts. Link it from a clone to wherever your agent loads skills:

```sh
git clone https://github.com/ky13/eta ~/code/eta
mkdir -p ~/.omp/agent/skills && ln -s ~/code/eta/skills/eta ~/.omp/agent/skills/eta   # omp
mkdir -p ~/.claude/skills && ln -s ~/code/eta/skills/eta ~/.claude/skills/eta         # Claude Code
```

One-file copy for a machine without the repo:

```sh
d=$(mktemp -d) && cp -r eta "$d" && python3 -m zipapp "$d" -m eta.cli:run -p '/usr/bin/env python3' -o eta.pyz
```

`eta.pyz` runs like the old single-file script, and plugins in `~/.config/eta/plugins/` still load.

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

`core.with_pending(children, hist, live)` adds children the history knows but the source hasn't listed yet as `queued`, so a live job shows its whole remaining shape. `core.cached(key, fetch)` keeps a fetch for an hour in `~/.cache/eta/`. `core.http_json(url, headers)` raises `ApiError`, which prints as a per-target error.

### Plugins

Drop a module in `~/.config/eta/plugins/` and it loads on every run. A minimal one, a download that knows its byte count:

```python
import os, re
from eta.core import Item

USAGE = "  file:PATH:BYTES   a file growing toward a known size"

def match(t):
    m = re.fullmatch(r"file:(.+):(\d+)", t)
    return m and (m[1], int(m[2]))

def items(ref, opts):
    path, size = ref
    st = os.stat(path)
    return path, [Item(os.path.basename(path), "running", started=st.st_ctime,
                       progress=min(st.st_size / size, 1.0))]
```

No history needed: with `progress` and no `samples` the time left comes from the pace so far.

Plugins are where setup-specific sources belong: a private CI, an internal deploy tool, one team's script whose log lines mark its phases. A plugin can import anything from `eta.core` (`Item`, `cached`, `http_json`, `fmt`) and keep its own history in `core.CACHE`, as the built-in sources do.

## Built-in sources

### GitHub

- **Actions job:** history is the same job name in the same workflow (by workflow ID, so renaming the workflow file keeps it, renaming the job doesn't), over its last 20 successful runs.
- **PR check:** resolved through `details_url`. An Actions job URL gets its workflow's history. A Pulumi URL gets that stack's, matched by the Pulumi GitHub app's check names (`<stack> - <op> deployment` is the whole deployment, `<stack> - Update (<op>)` is the `pulumi <op>` step). Third-party checks get none.
- **A job that never succeeds** (an advisory, continue-on-error job) gets the durations of its failed runs in those same workflow runs, labeled `median 33m of failed runs, n=17`.
- **Not finalized:** a check run or job with a `conclusion` while its `status` is still `in_progress` is done, `success (GitHub hasn't finalized)`. GitHub sometimes leaves a finished job that way.
- **Reruns:** a PR shows only the newest check run per check (name and app), as GitHub's own rollup does, so a failed run that a rerun replaced (a title lint re-triggered by a title edit) doesn't show or fail `--until-done`.
- **Queue waits:** history also keeps each successful job's wait for a runner (`started_at − created_at`), and a queued Actions job gets `queued` (a job's `created_at`, a check run's `started_at`) so a runner that never comes shows as stuck. GitHub cancels a job that has waited 24 hours.
- Cold call about 20 s (20 runs × jobs, 8 threads), warm 1 or 2 requests. A run's workflow ID, name and number are cached forever, since they never change.

### Pulumi Deployments

History is the same stack and operation (`update`, `preview`, `destroy`), steps by name, from the last 20 succeeded deployments (up to 3 pages of 100). Without `--steps` a running deployment still gets one child row for its current step. A deployment held by a paused stack queue shows as paused.

`org/project/stack#N` shows deployment N alone. Queued, it says how many deployments are ahead of it and when it starts and finishes: Pulumi runs a stack's deployments one at a time, oldest first, so the wait is the running one's median minus its elapsed (not below 0) plus each queued one's median: `queued, 6 ahead, starts in ~1h28m, done in ~1h46m (median 17m, n=20)`. That wait is also the item's `wait`, so a header row and the terminal's time column show the `done in` figure. A running deployment over its median counts as 0 left, so the wait can come in short. N must be among the stack's last 100 deployments.

### Moonraker (3D prints)

For Klipper or Kalico printers. One request for printer state, one for the job history (both on the LAN, not cached).

- **Progress** is the slicer's own (`M73`, which is in slicer time), else the share of the file read.
- **Expected total**, first that applies:
  1. The same file's completed prints. A re-print of one G-code runs to within a second.
  2. The slicer's estimate × a correction ratio. The ratio starts as the median actual/estimate over the printer's last 20 completed prints and hands over to this print's own pace by 20% progress, because the slicer's error is per model (1.04 to 1.37 on one printer) and steady within a print.
  3. No estimate in the file: the pace so far.
- **Time** is print time as Klipper counts it: from the first extrusion, pauses excluded. Heat-up and mesh before that are not counted.

## Known limits

- **Job-level median ignores progress inside the job.** Steps already done don't shrink a CI job's estimate. Step-sum would be tighter: `max(0, median(current step) − elapsed in it)` plus the medians of steps not started.
- **Only successful runs feed history**, unless a job has none (then its failed runs do). A job that usually fails late looks short.
- **Median only.** No spread, so a bimodal job (cache hit or miss) gets one misleading number.
- **No recency weighting.** A job that got 2× faster last week averages in the old runs until they age out.
- **Matrix jobs** match by exact name (`build (linux)`), so each leg has its own history and a renamed matrix value starts from zero.
- **Repeated step names** in one job (`Starting User Configured Setup Step`) pool into one history.
- **Repeated check names** on one commit (two `Python 3.10 on windows-latest` runs from different workflows) show as identical rows, and "seen in flight" goes by name, so a finished twin of a running check can count as `✓`.
- **No PR-level ETA.** One row per check, no "green in ~X" over the critical path.
- **The run → workflow cache file grows without bound.**
- **Pulumi** looks at up to 3 pages of 100 deployments, so a stack dominated by previews may not find 20 updates.
- **Moonraker** has no current layer (Orca doesn't send `SET_PRINT_STATS_INFO`), and a re-slice of the same model is a new file to the same-file rule.

## Ideas

- **Sources:** a local command recorder (`eta run -- make build` times a command and keeps its history, which makes anything a source), log-line milestones, GitLab CI, Buildkite, Kubernetes rollouts and Jobs, Terraform Cloud, cloud long-running operations.
- **Estimators:** step-sum, a range from p25 and p75, recency weighting, conditioning on branch or cache hit, a pipeline critical path over `needs:`.
- **UX:** `--json` for scripts and status bars, a one-line mode.

## License

MIT, see `LICENSE`.
