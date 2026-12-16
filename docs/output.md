# Reading eta's output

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

## The eta-pane panel

`eta-pane <targets and flags>` runs `eta --until-done --panel` in a pane split above the current one. It works only inside Rex (`REX_BLOCK` set) or the Herdr app (`HC_TERMINAL_ID` set), and needs `jq`.

- Keeps focus where it was, and replaces the tab's earlier eta pane, so rerun it when the targets change.
- Sized once to eta's first frame, 2 to 10 rows (`ETA_PANE_MIN`, `ETA_PANE_MAX`); after that the size is yours to change by hand. A taller frame scrolls inside the pane.
- Redraws every 30 s unless the args pass `--watch=N`. Once the wait is over, the last frame and the summary stay up for 10 minutes (`ETA_PANE_LINGER` seconds), then the pane closes. `eta-pane --close` closes it now.
- The script is `eta/pane.sh`; its header has the pane mechanics.

`--panel` draws the frame as one rounded box in pwatch's style, a section per target:

![eta-pane with three targets: a PR waiting on an approval, a print, and a finished PR](panel-several.png)

- The edge above a section has the target's state glyph, its label, and its counts when it has more than one row. The top edge ends in the time of the last fetch.
- Inside are the rows a terminal shows, names without the label in front (`ninja-lock_PLA`, not `printer ninja-lock_PLA`), their columns lined up across sections. An `all` row (the header row's bar and numbers) leads unless the target has exactly one row to show; a target with exactly one shows it even among several. A target with nothing in flight shows its one finished item, or `nothing in flight`.
- A target that failed to load is a red section with the error. The scroll mark sits on the right border.
- Borders and titles use pwatch's colors (Textual's default theme). Piped output ignores `--panel`.
- The screenshots come from `docs/screens.py`, which draws canned items with the real panel code. Rerun it after a change to how panels look.