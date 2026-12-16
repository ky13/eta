# eta

CLI that estimates time left for things in flight. `README.md` is for people deciding whether to use it, so keep it short. Detail lives in `docs/`: `output.md` (what every part of the output means), `sources.md` (each built-in source, known limits), `plugins.md` (how estimates work, the `Item` contract, plugins), `pwatch.md`.

- `eta/core.py` is source-independent: `Item`, `describe` (the estimate), `rows`, `render`, `paint`, `panel` (the `--panel` box), cache and HTTP helpers. No vendor vocabulary in it: each source maps its states to `queued | running | waiting | paused | done`.
- `eta/pane.sh` is `eta-pane` (Rex or Herdr app), run through `eta/pane.py` so its own install's `eta` comes first on PATH. It passes `--panel`; plain `eta` on a terminal stays the unboxed rows.
- `skills/eta/SKILL.md` is the agent skill. Keep its targets, flags and `eta-pane` terminals in step with the CLI and `pane.sh` when they change.
- **Public repo, add-ons outside it.** Nothing personal or specific to one setup goes in: no hostnames, people, employers or private services in code, docs, examples or commit messages. A source for a private system or one team's tooling is a plugin in `~/.config/eta/plugins/` (`docs/plugins.md`); a personal notify command or default target is a wrapper in one's own dotfiles.
- `eta/sources/*.py` are the built-in sources, `eta/cli.py` loads plugins from `~/.config/eta/plugins/` and dispatches (first `match` wins, plugins first, Pulumi last).
- `eta/printwatch.py` is `pwatch`, a live panel for one Moonraker printer. It reuses the Moonraker source's estimate and stays separate from eta's item rows. `contrib/pwatch-pane` opens it in a Rex pane.
- Constraints: Python 3.11+, stdlib only, read-only against every API (GET only). It also runs on machines with no route to this repo's host, carried as a zipapp (`docs/plugins.md`, One-file copy), so nothing in the core or the GitHub and Pulumi sources may assume a particular network.
- Secrets never go on argv or into output.
- Checks: `python3 -m eta --help`, then a real target per source touched. Without a live stack or printer to try, compare the source's output with the previous commit on canned API responses.
