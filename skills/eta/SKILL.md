---
name: eta
description: Report time left with eta while waiting on a PR's checks, a GitHub Actions run, a Pulumi deployment or a 3D print, and show it live in an eta pane in Rex or the Herdr app. Use whenever a session starts or keeps waiting on CI, a deploy or a print.
---

# eta while waiting on CI, a deploy or a print

Read-only: eta never triggers, approves, pauses or cancels anything. The first call for a GitHub or Pulumi target in an hour takes about 20 s; later ones are cached.

## Report an ETA, don't guess

While a PR's checks, an Actions run, a Pulumi deployment or a print is in flight, run `eta <target>` and paste its output in a ```text block so the bars line up:

```sh
eta owner/repo#N             # checks on a PR's head commit (or the PR URL)
eta owner/repo/runs/ID       # jobs of one Actions run (or the run URL)
eta org/project/stack        # Pulumi Deployments of a stack
eta org/project/stack#N      # one Pulumi deployment (N = deployment number), with the queue ahead
eta print:HOST               # the print on a Moonraker (Klipper) printer
```

`eta --help` lists every target the install knows, plugins included, so check it before deciding something isn't covered. Waiting on one Pulumi deployment, target it alone with `org/project/stack#N`: it shows the queue ahead and when yours starts and finishes. `--steps` adds each job's steps, `--all` includes finished items. Several targets go in one call.

`eta --until-done <target>` blocks until everything it saw in flight finishes, prints a one-line summary and exits 0 if all of it succeeded, 1 otherwise. Use it instead of a sleep-and-poll loop. `--notify CMD` runs CMD with that summary when it's done, if the user wants to hear about it.

## Show the wait in an eta pane

In Rex (`REX_BLOCK` set) or the Herdr app (`HC_TERMINAL_ID` set), when a wait starts, run `eta-pane <target>` once (same targets and flags as `eta`). It opens a short pane above this one without taking focus, drawn as a bordered panel with a section per target. It replaces this tab's earlier eta pane (rerun it when the targets change), and closes itself 10 minutes after the wait is over. `eta-pane --close` closes it now if the wait is dropped. The pane doesn't replace the pasted `eta` output in the final message.

In any other terminal, skip the pane.

## Needs

- GitHub targets: `gh` logged in.
- Pulumi targets: a token in `~/.pulumi/credentials.json` (`pulumi login`). A `401 SAML SSO reauthorization is required` error means signing in to the org in the Pulumi console again.
- Prints: network reach to the printer's Moonraker API (port 7125 by default).
- `eta-pane`: Rex or the Herdr app, and `jq`.
