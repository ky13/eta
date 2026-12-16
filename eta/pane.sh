#!/usr/bin/env bash
# eta-pane: show `eta --until-done --panel <args>` in a pane above this agent's pane
# (Herdr app or Rex), sized once to eta's first frame, 2 to 10 rows; after that the
# size is yours to change by hand. A taller frame scrolls inside
# the pane: the wheel, or arrows, j/k, page up/down, g/G. Replaces
# the tab's existing eta pane, keeps focus where it was. Redraws every 30 s unless
# the args pass --watch=N. Once everything it saw in flight has finished, the last
# frame and eta's summary stay up for 10 min, then the pane closes itself. Started
# with nothing in flight, it waits for a start.
#
# Usage: eta-pane <eta targets and flags>   e.g. eta-pane owner/repo#123
#        eta-pane --close                    close this tab's eta pane now
# Env:   HC_TERMINAL_ID (Herdr app) or REX_SESSION/REX_BLOCK (Rex), ETA_PANE_MIN /
#        ETA_PANE_MAX rows (default 2 / 10), ETA_PANE_LINGER seconds (default 600)
# Read-only toward GitHub and Pulumi; changes only this tab's layout.
set -euo pipefail

self=$(realpath "${BASH_SOURCE[0]}")
min_rows=${ETA_PANE_MIN:-2}
max_rows=${ETA_PANE_MAX:-10}
linger=${ETA_PANE_LINGER:-600}

[[ -n ${HC_TERMINAL_ID:-}${REX_BLOCK:-} ]] || { echo "eta-pane: needs a Herdr app or Rex terminal (HC_TERMINAL_ID and REX_BLOCK unset)" >&2; exit 1; }
(($#)) || { sed -n '2,14s/^# \{0,1\}//p' "${BASH_SOURCE[0]}" >&2; exit 2; }
# The pane's shell is a fresh login shell, so eta goes in by absolute path. The
# eta-pane entry point puts its own install's eta first on PATH.
eta_bin=
[[ $1 == --fit || $1 == --close ]] || eta_bin=$(command -v eta) || { echo "eta-pane: eta not found on PATH" >&2; exit 1; }

every=--watch=30
for a in "$@"; do [[ $a == --watch* ]] && every=; done
# The pane runs your login shell, so it gets the PATH (gh, curl) your terminals have.
shell=${SHELL:-/bin/sh}

# Rows eta's frame has: the rows on screen plus the rows its ↑N ↓N mark counts out
# of view, clamped to min..max.
want_rows() {
  local want n
  want=$(grep -c . <<<"$1")
  for n in $(grep -Eo '(↑|↓)[0-9]+' <<<"$1" | tr -dc '0-9\n'); do want=$((want + n)); done
  echo $((want < min_rows ? min_rows : want > max_rows ? max_rows : want))
}

# Rex: the eta pane is a block labeled eta-pane, split above this agent's block.
if [[ -z ${HC_TERMINAL_ID:-} ]]; then
  # A terminal restored by Rex 1.0.1 has REX_BLOCK but no REX_SESSION
  sid=${REX_SESSION:-$(rex whoami --json | jq -r .session_id)}
  # --fit <block below>, in the eta pane beside eta: one resize of the split's ratio
  # to fit eta's first frame (the screen stays blank until eta's first fetch), then
  # it exits so a resize by hand sticks. Each block of the split gets ceil(ratio ×
  # (both blocks' rows + 2·chrome)) − chrome rows (measured 2026-12-10: chrome 3), so the
  # ratio comes from the sizes, never from the current ratio. Rex holds the pane at
  # 4 rows at least, and a hidden tab's pane keeps reporting its last rows, so it waits
  # for the rows or the ratio to move after its resize (Rex laying it out, or a resize
  # by hand) before exiting. Also ends once either block is gone.
  if [[ $1 == --fit ]]; then
    set +e
    below=$2
    chrome=3
    screen_args='{"area":{"from":{"tag":"active","x":0,"y":0}}}'
    want=  # rows for eta's first frame
    sent=  # "ratio rows" at the resize
    while sleep 3; do
      size=$(rex block call -s "$sid" -b "$REX_BLOCK" size) || exit 0
      rb=$(rex block call -s "$sid" -b "$below" size 2>/dev/null | jq .rows)
      [[ $rb =~ ^[0-9]+$ ]] || exit 0
      (($(jq '.desired | length' <<<"$size"))) || continue
      r=$(jq .rows <<<"$size")
      if [[ -z $want ]]; then
        screen=$(rex block call -s "$sid" -b "$REX_BLOCK" format "$screen_args" | jq -r .content)
        grep -q . <<<"$screen" || continue
        want=$(want_rows "$screen")
      fi
      ((r == want)) && exit 0
      ratio=$(rex session inspect "$sid" --json |
        jq --arg b "$REX_BLOCK" '[.. | objects | select(has("split")) | .split | select(.before.block_id == $b) | .ratio][0] // empty')
      [[ -n $ratio ]] || continue
      ratio=$(printf %.4f "$ratio")
      if [[ -n $sent ]]; then
        [[ "$ratio $r" == "$sent" ]] && continue
        exit 0
      fi
      new=$(awk -v w="$want" -v t="$((r + rb + 2 * chrome))" -v c="$chrome" 'BEGIN { n = (w + c - 0.5) / t; printf "%.4f", (n < 0.02 ? 0.02 : (n > 0.6 ? 0.6 : n)) }')
      rex api call -s "$sid" session.resize_pane "$(jq -nc --arg a "$REX_BLOCK" --arg b "$below" --argjson r "$new" \
        '{direction:"vertical", before_block_id:$a, after_block_id:$b, ratio:$r}')" >/dev/null
      sent="$new $r"
    done
    exit 0
  fi

  win=$(rex block inspect -s "$sid" "$REX_BLOCK" --json | jq -r .block.window_id)
  rex session inspect "$sid" --json |
    jq -r --arg w "$win" '.windows[] | select(.window_id == $w) | .layers[].blocks[] | select(.label == "eta-pane") | .block_id' |
    while read -r b; do rex block close -s "$sid" "$b"; done
  [[ $1 == --close ]] && exit 0

  # --fit reads nothing: its stdin is /dev/null so the keys that scroll all reach eta
  cmd="$(printf '%q ' /bin/bash "$self") --fit $(printf '%q' "$REX_BLOCK") </dev/null >/dev/null 2>&1 & $(printf '%q ' "$eta_bin" --until-done --panel ${every:+"$every"} "$@"); sleep $linger"
  new=$(rex split -s "$sid" -b "$REX_BLOCK" --split=above --ratio 15 --label eta-pane --focus=false --shell=none --json -- "$shell" -lc "$cmd")
  echo "eta pane $(jq -r '.block_ids[0]' <<<"$new"): sized once to eta's first frame ($min_rows-$max_rows rows) when this tab is shown; resize it by hand after"
  exit 0
fi

app() { herdr-app do "$1" "$2" >/dev/null; }
rows() { hc get "$1" | jq .rows; }
label() { hc get "$1" | jq -r '.labels["eta-pane"] // empty'; }
my_tab() { herdr-app ls | jq -c --arg t "$HC_TERMINAL_ID" '[.spaces[].tabs[] | select(any(.terminals[]; .terminal == $t))][0]'; }
pane_of() { jq -r --arg t "$1" '.terminals[] | select(.terminal == $t) | .pane' <<<"$2"; }

# --fit runs in the eta pane itself, beside eta. It sizes the pane once to eta's first
# frame (want_rows), then exits so a resize by hand sticks; eta redraws on the resize.
# Herdr resizes only panes on screen, so it waits for the tab to be shown and for the
# frame (blank until eta's first fetch); it starts once the parent has labeled the
# pane (after its swap).
if [[ $1 == --fit ]]; then
  set +e
  until [[ $(label "$HC_TERMINAL_ID") == 1 ]]; do sleep 0.5; done
  tab=$(my_tab)
  pane=$(pane_of "$HC_TERMINAL_ID" "$tab")
  tab_id=$(jq -r .id <<<"$tab")
  ppr=16  # px per row: a guess, then measured from each resize
  while sleep 3; do
    [[ $(herdr-app status | jq -r .tab) == "$tab_id" ]] || continue
    screen=$(hc read "$HC_TERMINAL_ID")
    grep -q . <<<"$screen" || continue
    want=$(want_rows "$screen")
    r=$(rows "$HC_TERMINAL_ID")
    for _ in 1 2 3 4 5; do
      [[ $r =~ ^[0-9]+$ ]] || break
      delta=$((r - want))
      ((delta)) || break
      dir=up
      ((delta > 0)) || { dir=down; delta=$((-delta)); }
      px=$((delta * ppr))
      app pane.resize "$(jq -nc --arg p "$pane" --arg d "$dir" --argjson px "$px" '{pane:$p, direction:$d, px:$px}')" || break
      sleep 0.4
      r2=$(rows "$HC_TERMINAL_ID")
      moved=$((r > r2 ? r - r2 : r2 - r))
      ((moved)) || break  # at a limit (the pane below can't give more)
      ppr=$(((px + moved - 1) / moved))
      r=$r2
    done
    exit 0
  done
fi

tab=$(my_tab)
own_pane=$(pane_of "$HC_TERMINAL_ID" "$tab")

# Close this tab's earlier eta pane (labeled eta-pane=1 at creation).
while read -r t p; do
  if [[ $(label "$t") == 1 ]]; then
    app pane.close "$(jq -nc --arg p "$p" '{pane:$p}')"
  fi
done < <(jq -r '.terminals[] | "\(.terminal) \(.pane)"' <<<"$tab")
[[ $1 == --close ]] && exit 0

focused=$(herdr-app status | jq -r .focused_pane)
# Login shell for gh's PATH. eta starts at once so --until-done sees what's in
# flight now; --fit sizes the pane to the first frame once the tab is shown.
cmd="$(printf '%q ' /bin/bash "$self") --fit </dev/null >/dev/null 2>&1 & $(printf '%q ' "$eta_bin" --until-done --panel ${every:+"$every"} "$@"); sleep $linger"
new=$(herdr-app do pane.split "$(jq -nc --arg p "$own_pane" --arg c "$cmd" \
  --arg s "$shell" '{direction:"down", pane:$p, argv:[$s,"-lc",$c]}')")
pane=$(jq -r .pane <<<"$new")
term=$(jq -r .terminal <<<"$new")
app pane.swap "$(jq -nc --arg p "$pane" --arg t "$own_pane" '{pane:$p, target:$t}')"
app pane.focus "$(jq -nc --arg p "$focused" '{pane:$p}')"
hc label "$term" eta-pane=1 >/dev/null
echo "eta pane $pane (terminal $term): sized once to eta's first frame ($min_rows-$max_rows rows) when this tab is shown; resize it by hand after"
