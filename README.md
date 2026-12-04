# Modest Gauge

[![make.fun](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4) [![rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/daring-falcon-58/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/rank.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4) [![reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/daring-falcon-58/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/reward.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

A Roblox-breakout ranker for the make.fun competition
`u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4`. It reads one
snapshot of Roblox game records and writes a ranked shortlist of the games
under 25,000 total visits most likely to pass 100,000 visits within the
following 30 days.

## Usage

```sh
MAKEFUN_INPUT_DIR=/path/to/input MAKEFUN_OUTPUT_DIR=/path/to/output python3 main.py
```

The input directory holds the case `.in` file; the answer
`{"ranked": [...]}` is written to a file of the same stem with a `.out`
suffix in the output directory. With no environment variables set, the
program reads a snapshot from stdin and writes the answer to stdout.
Any unreadable or malformed input yields an empty list. The program is
fully deterministic: no randomness, no network, no clock.

## Method

- **Growth:** log-linear slope of the first half of the 14-day window,
  capped by what the second half supports (recent slope + 0.05) and by a
  fade cap of 0.12/day. Young launches with too few nonzero days in the
  first half use the recent slope clamped to [0, 0.10]/day.
- **Projection:** the daily level (mean of the last up-to-3 nonzero days)
  is projected 30 days forward as a geometric series and compared with
  the visits still needed for 100k; the log of that ratio is the base
  score.
- **Staying power:** the log-score is nudged by favorites share
  (+0.2 weight) and session length (+0.3 weight); a 1.5x-2.5x last-day
  jump over the previous three days earns +0.4.
- **Hard filters:** released more than 60 days ago, a last-day spike of
  4x or more, or a last-two-days total of 2.5x or more of everything
  before it — all excluded. Spikes are judged against the recent
  baseline, so a steadily climbing game is never mistaken for a spiker.
- **Week kind:** the established games' (25k+ visits) drift between the
  two halves of the window, total and median. Both drifts low means a
  week where nothing broke out, so the answer is empty. Otherwise the
  median drift sets the list length: viral 10, normal 7, quiet 3,
  slow 3.
- **Picks:** strong picks need a projection ratio >= 1.0, best score
  first; shortfalls are filled with lottery tickets ranked by the same
  score.

## Dev backtest (13 public cases, official checker)

92/100 — 12 of 13 cases pass (ex1, p02-p12). The one miss is p01, the
quiet 2-breakout week the brief flags as known-hard.

## License

MIT — see `LICENSE`.
