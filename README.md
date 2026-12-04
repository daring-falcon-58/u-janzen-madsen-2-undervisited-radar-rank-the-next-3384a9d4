# Undervisited Radar: Rank the Next Roblox Breakout

A program that reads a snapshot of Roblox game records and ranks the new
titles under 25,000 visits most likely to pass 100,000 visits within the
next 30 days.

## How to run

```sh
python3 main.py
```

The program reads every `*.in` file in `MAKEFUN_INPUT_DIR` (default
`/input`) and writes a `*.out` answer file with the same stem into
`MAKEFUN_OUTPUT_DIR` (default `/output`). With no input directory present
it reads one snapshot JSON object from stdin and writes the answer
`{"ranked": [...]}` to stdout.

Each snapshot is `{"snapshot_date": "YYYY-MM-DD", "games": [...]}` where a
game carries `id`, `name`, `creator`, `visits`, `favorites`,
`avg_session_min`, `days_since_release` and 14 daily visit counts
(`daily_visits`, oldest first). The answer lists at most 10 game ids, all
under 25,000 visits, likeliest breakout first; an empty list means the
week is judged a no-breakout week.

## Method

Growth is the log-linear slope of the **first half** of the 14-day window:
the last days are where one-day spikes land, and the early slope predicts
the implied 30-day growth rate far better than the recent slope. The
estimate is capped by what the second half still supports (recent slope +
0.05) and at 0.18/day (0.10/day for young games with too few positive
early points to fit a slope on).

The daily level (mean of the last 3 days) is projected 30 days forward at
that growth rate and compared with the visits still needed to reach
100k; a projection ratio >= 1.0 makes a strong pick. Favorites share and
session length nudge the log-score (+0.2 / +0.3 weights) and a clean
1.5x-2.5x last-day jump earns +0.4.

Hard filters (no breakout in the practice weeks trips them): age over 60
days, a last-day spike of 4x or more over the previous day, or the last
two days totalling 2.5x or more of everything before them.

The week kind comes from established-game drift: total drift is the
established games' total daily visits over the last 3 days vs the first
3, median drift is the median per-game second-half / first-half ratio.
When total drift is below 0.90 and median drift below 0.88 the week is
judged a no-breakout week and the answer is empty. Otherwise the median
drift sets the list length: 10 / 7 / 5 / 3 for viral / normal / quiet /
slow weeks. (The median drift is what separates the week kinds on the
practice weeks: viral >= 1.20, normal 1.00-1.03, quiet 0.92-0.97,
no-breakout <= 0.87. A half-sums total drift does not separate them: a
quiet week can out-drift a viral one.) Shortfalls below the list length
are filled with lottery tickets ranked by favorites, session length and
daily level.

## Backtest

Scored with the official checker shipped in the kit
(`examples/reference/checker/pack/main.ts`), one run of `main.py` per
case, on the 13 public examples (ex1 + p01-p12). R4 results (after the
drift revision; the first-pass numbers are in the build record):

| Case | Kind | Score | Bar | Result | Points |
|------|------|-------|-----|--------|--------|
| ex1 | example | 1.0000 | 1.0 | pass | 4 |
| p01 | quiet (2 breakouts) | 0.2140 | 0.4 | **fail** | 0 |
| p02 | quiet (2) | 0.4852 | 0.4 | pass | 8 |
| p03 | quiet (3) | 0.4704 | 0.4 | pass | 8 |
| p04 | normal (5) | 0.5667 | 0.4 | pass | 8 |
| p05 | normal (4) | 0.4483 | 0.4 | pass | 8 |
| p06 | normal (7) | 0.5546 | 0.4 | pass | 8 |
| p07 | viral (15) | 0.6719 | 0.4 | pass | 8 |
| p08 | viral (14) | 0.7126 | 0.4 | pass | 8 |
| p09 | viral (16) | 0.6529 | 0.4 | pass | 8 |
| p10 | no-breakout | 1.0000 | 0.4 | pass (empty list) | 8 |
| p11 | no-breakout | 1.0000 | 0.4 | pass (empty list) | 8 |
| p12 | no-breakout | 1.0000 | 0.4 | pass (empty list) | 8 |

**Total dev points: 92 / 100. 12 of 13 dev cases pass.**

The R4 first pass scored 44 / 100: it returned non-empty lists on all
three no-breakout weeks (p10-p12, score 0) and used the half-sums total
drift for the list-length bands, which gave a quiet week (p02) a
10-pick list and a viral week (p07) a 7-pick list. The revision fixed
both: total drift is now the last-3-days vs first-3-days established
total, the bands follow the median drift, and the no-breakout rule
(total < 0.90 and median < 0.88) fires on all three no-breakout weeks
and none of the breakout weeks.

## Notes

- The program is deterministic: identical input bytes give identical
  output bytes (ties break by game id, no randomness, no time or network).
- It runs in well under the 2-second per-case cap (a fraction of a second
  per case including interpreter start).
- Flat-then-ignite games are mostly missed: about a fifth of practice
  breakouts show no growth at the snapshot and ignite inside the 30 days;
  favorites/session carry only a weak signal for them, so they surface
  only as lottery fill.
