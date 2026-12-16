# pwatch: a printer panel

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
