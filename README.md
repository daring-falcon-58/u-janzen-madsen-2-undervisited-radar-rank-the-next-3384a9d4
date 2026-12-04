[![Bounty](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![Rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/daring-falcon-58/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/rank.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![Reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/daring-falcon-58/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/reward.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

# Undervisited Radar: Rank the Next Roblox Breakout

Entry for the [make.fun bounty](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4): a program that reads a snapshot of Roblox game records and ranks the games under 25,000 total visits most likely to pass 100,000 visits within the 30 days after the snapshot.

`main.py` is the whole entry: pure Python 3.13 standard library, no network, deterministic, ~0.1 s per snapshot. It reads every `*.in` file in `MAKEFUN_INPUT_DIR` (default `/input`) and writes the matching `<id>.out` into `MAKEFUN_OUTPUT_DIR` (default `/output`); with no `.in` files it reads one snapshot from stdin and writes the answer to stdout.

## Methodology

The signal is a game's **latent growth rate**, read off its daily visits — but not the way you would first guess.

### Growth is measured on the first half of the window

A game's daily visits in the last days of the window are where one-day spikes land, so a slope fitted there is mostly spike noise. Across the 12 practice snapshots, the slope of the *first* 7 days predicts a game's implied 30-day growth rate far better (correlation 0.51) than the slope of the *last* 7 days (correlation 0.01). The program therefore fits a log-linear slope to the first half of the 14-day window and projects the game's current daily level 30 days forward at that rate (capped at 0.18/day; young games with too few early points fall back to the whole-window slope capped at 0.10/day, because a slope fitted on 2–4 points is mostly noise).

One guard on top: the rate used is capped by what the second half still supports (recent slope + 0.05). A game whose early burst has already faded should not keep projecting at its early rate — this single change lifts the mean breakout-week score from 0.48 to 0.54 on the practice set.

### Projection vs. the visits still needed

Daily level is the mean of the last 3 days. Projected 30-day visits = level × Σ(1+g)^t for t = 1..30. The core score is log(projected / (100,000 − visits)). Favorites share and session length nudge it: score += 0.2·log(fav/visits ÷ 0.05) + 0.3·log(session ÷ 13). A last day 1.5–2.5× the previous maximum is a recent acceleration, not a spike, and earns a +0.4 bonus.

### Hard filters

- Games with 25,000+ visits are ineligible by the rules.
- Games older than 60 days never break out in the practice data (0 of 872) — excluded.
- Spike games are excluded: a last day ≥ 4× the previous maximum, or the last two days ≥ 2.5× everything before them (0 of 68 practice breakouts trip either filter, while they catch 63+ fakes).

### Week classifier and list length

The week's kind is read off the established games (25k+ visits): their total drift from the first to the last day of the window, plus the median per-game drift.

- No-breakout weeks collapse: total drift 0.81–0.82 and median drift 0.72–0.77 in practice, vs. ≥ 0.93 / ≥ 0.89 for the quietest breakout week. When total drift < 0.88 **and** median drift < 0.85, the answer is the empty list (worth 5 hidden points each — a wrong non-empty list scores 0 there).
- List length follows the same drift: ≥ 1.3 (viral) → 10 picks; ≥ 1.1 (normal) → 7; ≥ 0.95 → 5; below that → 3. This matters because the denominator is max(#picks, #breakouts): listing 10 names on a 2-breakout week dilutes even a perfect top-2 to ~0.35, while listing fewer than the breakout count is free — every extra pick up to that count only adds expected score.
- Only games projecting to at least the target (ratio ≥ 1.0) are listed on their own merits. When too few do, the list is filled up to its target length with lottery tickets ranked by favorites share, session length and current level (flat games do sometimes ignite after the snapshot, and when they do they tend to be young, well-liked and long-session).

## Backtest (official checker, dev bar 0.4)

| Case | Kind | Score | Result |
|------|------|-------|--------|
| ex1 | example | 1.0000 | pass (bar 1) |
| p01 | quiet (2 breakouts) | 0.2961 | fail |
| p02 | quiet (2) | 0.5087 | pass |
| p03 | quiet (3) | 0.4852 | pass |
| p04 | normal (5) | 0.5307 | pass |
| p05 | normal (4) | 0.4123 | pass |
| p06 | normal (7) | 0.5667 | pass |
| p07 | viral (15) | 0.6785 | pass |
| p08 | viral (14) | 0.7152 | pass |
| p09 | viral (16) | 0.6867 | pass |
| p10 | no-breakout | 1.0000 | pass (empty list) |
| p11 | no-breakout | 1.0000 | pass (empty list) |
| p12 | no-breakout | 1.0000 | pass (empty list) |

**12 of 13 dev cases pass; 92 of 100 dev points.** Mean score on the nine breakout weeks is 0.54.

### Honest caveats

- **p01 fails (0.30).** It is a 2-breakout quiet week: one breakout is a 3-day-old launch whose last days are *declining* (ranked 23rd — nearly unpredictable from the snapshot), the other a modest grower ranked 2nd. With only 2 breakouts, one miss at the top costs the whole case.
- **Flat-then-ignite games are mostly missed.** About a fifth of practice breakouts show no growth at the snapshot (flat daily visits, then ignition inside the 30 days). Favorites share and session length carry only a weak signal for them, so they are picked up only as lottery fill, not as ranked picks.
- **Scores are estimates, not guarantees.** The hidden weeks are fresh simulations; the drift bands and thresholds were tuned on 12 practice weeks, so a hidden week sitting between bands (e.g. drift 1.05–1.15) may get a slightly short or long list. The parameter plateau is broad (growth cap 0.16–0.20, quality weights 0.2–0.4 all give the same 92 dev points), which limits how much this can hurt.

## Verification

- Backtested with the official checker (`examples/reference/checker/pack/main.ts`) on all 13 dev cases: **12/13 pass, 92/100 dev points** (table above).
- Determinism: all 13 outputs byte-identical across two runs.
- Timing: all 13 cases in one invocation take 0.72 s total (~0.1–0.4 s per case including interpreter start; cap is 2 s).
- Edge cases verified: empty games list, all games ineligible, only growing game ineligible, malformed trailing text — all exit 0 with a valid answer.
- `grade-local` was **not** run: no Docker on the build machine. The direct checker runs above use the same checker the grader runs, so the scores are the same ones a local grade would report.
- Committed locally on `main` (not pushed); the full commit SHA is recorded in `SUBMIT-READY.md` in the workdir.

## Files

- `main.py` — the entry (only code file).
- `.makefun/owner.json` — payout wallet.
- `LICENSE` — MIT.
