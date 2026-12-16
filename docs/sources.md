# eta's built-in sources

## GitHub

Targets: `owner/repo#N` or `gh:owner/repo#N` (the checks on a PR's head commit), `owner/repo/runs/ID` (the jobs of one Actions run), or the github.com URL of either. Needs `gh` logged in (`gh auth login`); eta asks it for everything.

- **Actions job:** history is the same job name in the same workflow (by workflow ID, so renaming the workflow file keeps it, renaming the job doesn't), over its last 20 successful runs.
- **PR check:** resolved through `details_url`. An Actions job URL gets its workflow's history. A Pulumi URL gets that stack's, matched by the Pulumi GitHub app's check names (`<stack> - <op> deployment` is the whole deployment, `<stack> - Update (<op>)` is the `pulumi <op>` step). Third-party checks get none.
- **A job that never succeeds** (an advisory, continue-on-error job) gets the durations of its failed runs in those same workflow runs, labeled `median 33m of failed runs, n=17`.
- **Not finalized:** a check run or job with a `conclusion` while its `status` is still `in_progress` is done, `success (GitHub hasn't finalized)`. GitHub sometimes leaves a finished job that way.
- **Reruns:** a PR shows only the newest check run per check (name and app), as GitHub's own rollup does, so a failed run that a rerun replaced (a title lint re-triggered by a title edit) doesn't show or fail `--until-done`.
- **Queue waits:** history also keeps each successful job's wait for a runner (`started_at − created_at`), and a queued Actions job gets `queued` (a job's `created_at`, a check run's `started_at`) so a runner that never comes shows as stuck. GitHub cancels a job that has waited 24 hours.
- Cold call about 20 s (20 runs × jobs, 8 threads), warm 1 or 2 requests. A run's workflow ID, name and number are cached forever, since they never change.

## Pulumi Deployments

Targets: `org/project/stack` or `pulumi:org/project/stack` (a stack's deployments), `org/project/stack#N` (deployment N, with the queue ahead of it), or the app.pulumi.com URL of either (`…/deployments/N`). Needs `curl` and a token in `~/.pulumi/credentials.json` (`pulumi login`). The token goes to curl on its stdin, never on the command line.

History is the same stack and operation (`update`, `preview`, `destroy`), steps by name, from the last 20 succeeded deployments (up to 3 pages of 100). Without `--steps` a running deployment still gets one child row for its current step. A deployment held by a paused stack queue shows as paused.

`org/project/stack#N` shows deployment N alone. Queued, it says how many deployments are ahead of it and when it starts and finishes: Pulumi runs a stack's deployments one at a time, oldest first, so the wait is the running one's median minus its elapsed (not below 0) plus each queued one's median: `queued, 6 ahead, starts in ~1h28m, done in ~1h46m (median 17m, n=20)`. That wait is also the item's `wait`, so a header row and the terminal's time column show the `done in` figure. A running deployment over its median counts as 0 left, so the wait can come in short. N must be among the stack's last 100 deployments.

## Moonraker (3D prints)

Targets: `print:HOST[:PORT]` or `http://HOST[:PORT]`. For Klipper or Kalico printers. Needs network reach to the printer's Moonraker API (port 7125 by default). One request for printer state, one for the job history (both on the LAN, not cached).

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
