# eta

Time left for things in flight, estimated from how long the same thing took before: a PR's checks, a GitHub Actions run, a Pulumi deployment, a 3D print, or anything a plugin can describe.

A personal tool, shared as is: issues and pull requests are welcome, nothing is promised.

![eta-pane showing a PR's checks: running, one over its usual time, queued, and one waiting for approval with its link](docs/panel.png)

## Install

Python 3.11+, no other dependencies. With [uv](https://docs.astral.sh/uv/):

```sh
uv tool install git+https://github.com/ky13/eta   # eta, eta-pane and pwatch on your PATH
uv tool upgrade eta                                # later, to update
```

## Use

```sh
eta owner/repo#N             # checks on a PR (or paste the PR URL)
eta owner/repo/runs/ID       # jobs of one Actions run (or the run URL)
eta org/project/stack        # Pulumi Deployments of a stack
eta org/project/stack#N      # one deployment, with the queue ahead of it
eta print:HOST               # the print on a Moonraker (Klipper) printer

eta --watch TARGET           # redraw every 10 s until ctrl+c
eta --until-done TARGET      # wait until it's all finished, then exit 0 if everything passed
eta --notify CMD TARGET      # the same, then run CMD with a one-line summary
```

Several targets go in one call, and `--all` or `--steps` show more. `eta --help` lists every flag and target form, plugins included. eta only reads: it never triggers, approves, pauses or cancels anything. GitHub targets need `gh` logged in, Pulumi targets a `pulumi login`.

Each row shows a bar, the percent of the usual total, the time left, and elapsed time against the expected total, with every number labeled. A row waiting for approval gets the link to approve it underneath. [Reading eta's output](docs/output.md) explains each part.

## In a pane

`eta-pane TARGET` opens a small pane above the current one, the panel in the screenshot, and keeps it updated until everything is done. It's made for a coding agent's session: the agent keeps working while the wait stays on screen. It works in [Rex](https://superlogical.com) and the Herdr app, and needs `jq`. Focus doesn't move, a second `eta-pane` replaces the first, and the pane closes itself 10 minutes after the wait is over.

### For coding agents

`skills/eta/` is an agent skill: it has a session report `eta` output instead of guessing a finish time, wait with `--until-done` instead of polling, and open `eta-pane` when a wait starts. Link it from a clone:

```sh
git clone https://github.com/ky13/eta ~/code/eta
mkdir -p ~/.omp/agent/skills && ln -s ~/code/eta/skills/eta ~/.omp/agent/skills/eta   # omp
mkdir -p ~/.claude/skills && ln -s ~/code/eta/skills/eta ~/.claude/skills/eta         # Claude Code
```

## Printers: pwatch

`pwatch HOST` is a full live dashboard for one Moonraker printer: progress, layer, temperature graphs, fan and flow. See [pwatch](docs/pwatch.md).

## Plugins

A Python file in `~/.config/eta/plugins/` adds a target type: a private CI, an internal deploy tool, your team's scripts. [`examples/plugins/download.py`](examples/plugins/download.py) is a complete one to copy from. [Writing a source or plugin](docs/plugins.md) has the contract.

## More

- [Reading eta's output](docs/output.md): every glyph and number, several targets, stuck items, `--until-done` and `--notify`, the panel
- [Built-in sources](docs/sources.md): where each source's history comes from, known limits, ideas
- [Writing a source or plugin](docs/plugins.md): how estimates work, the `Item` contract, plugins
- [pwatch](docs/pwatch.md): the printer dashboard

From a clone, `uv tool install --editable .` makes your edits take effect at once.

## License

MIT, see `LICENSE`.
