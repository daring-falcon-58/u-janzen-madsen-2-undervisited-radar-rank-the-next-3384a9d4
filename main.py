#!/usr/bin/env python3
"""Undervisited Radar: rank the Roblox games most likely to break out.

Reads one snapshot ({"snapshot_date": ..., "games": [...]}) per *.in file in
MAKEFUN_INPUT_DIR (default /input) and writes {"ranked": [ids]} per *.out
file in MAKEFUN_OUTPUT_DIR (default /output). With no input directory it
reads a single snapshot from stdin and writes the answer to stdout.

Method (from the brief, tuned on the 12 public practice weeks):

* Growth is the log-linear slope of the FIRST HALF of the 14-day window.
  The last days are where one-day spikes land; the early slope predicts the
  implied 30-day growth rate far better than the recent slope.
* The growth estimate is capped by what the second half still supports
  (recent slope + 0.05) and at 0.18/day -- 0.10/day for young games with
  too few positive early points to fit a slope on.
* The daily level (mean of the last 3 days) is projected 30 days forward
  at that growth rate and compared with the visits still needed to reach
  100k.  A projection ratio >= 1.0 makes a strong pick.
* Favorites share and session length nudge the log-score (+0.2 / +0.3
  weights); a 1.5x-2.5x last-day jump earns +0.4.
* Hard filters (no breakout in practice trips them): age > 60 days, a
  last-day spike >= 4x the previous day, or the last two days >= 2.5x
  everything before them.
* The week kind comes from established-game drift: total drift is the
  established games' total daily visits over the last 3 days vs the first
  3, median drift is the median per-game second-half / first-half ratio.
  Both drifts below 0.90 / 0.88 means a no-breakout week: return an empty
  list.  Otherwise the median drift sets the list length: 10 / 7 / 5 / 3
  for viral / normal / quiet / slow weeks.
* Shortfalls below the list length are filled with lottery tickets ranked
  by favorites / session length / daily level.

Only games under 25,000 total visits may be picked.  Output is
deterministic: ties break by game id.
"""

import json
import math
import os
import sys

ELIGIBLE_VISITS = 25000
BREAKOUT_VISITS = 100000
HORIZON_DAYS = 30
MAX_PICKS = 10

GROWTH_CAP = 0.18          # max daily log-growth for a mature game
YOUNG_GROWTH_CAP = 0.10    # max daily log-growth with too few early points
FADE_ALLOWANCE = 0.05      # second half may support first-half slope + this
MIN_EARLY_POINTS = 3       # positive first-half days needed for a full slope

FAV_WEIGHT = 0.2           # favorites-share nudge weight on the log-score
FAV_BASELINE = 0.07        # favorites share that earns no nudge either way
SESSION_WEIGHT = 0.3       # session-length nudge weight on the log-score
SESSION_BASELINE = 8.0     # minutes; SESSION_SPAN either way saturates it
SESSION_SPAN = 4.0
JUMP_BONUS = 0.4           # last-day jump of 1.5x-2.5x over the previous day
JUMP_LOW = 1.5
JUMP_HIGH = 2.5

MAX_AGE_DAYS = 60          # hard filter: no practice breakout is older
SPIKE_RATIO = 4.0          # hard filter: last day >= 4x the previous day
BURST_RATIO = 2.5          # hard filter: last two days >= 2.5x all before

EMPTY_TOTAL_DRIFT = 0.90   # no-breakout week when total drift is below this
EMPTY_MEDIAN_DRIFT = 0.88  # ... and median drift is below this
VIRAL_DRIFT = 1.15         # list length 10 (median drift)
NORMAL_DRIFT = 0.99        # list length 7
QUIET_DRIFT = 0.90         # list length 5, else 3 (slow)


def clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


def log_slope(values):
    """Least-squares slope of log(value) against day index, positive days only.

    Returns None when fewer than two positive days are available.
    """
    pts = [(i, math.log(v)) for i, v in enumerate(values) if v > 0]
    if len(pts) < 2:
        return None
    n = len(pts)
    sx = sum(p[0] for p in pts)
    sy = sum(p[1] for p in pts)
    sxx = sum(p[0] * p[0] for p in pts)
    sxy = sum(p[0] * p[1] for p in pts)
    den = n * sxx - sx * sx
    if den == 0:
        return None
    return (n * sxy - sx * sy) / den


def median(xs):
    xs = sorted(xs)
    n = len(xs)
    if n == 0:
        return 1.0
    if n % 2:
        return xs[n // 2]
    return 0.5 * (xs[n // 2 - 1] + xs[n // 2])


def project_30d(level, growth):
    """Total visits over the next 30 days if daily level grows at `growth`."""
    if level <= 0:
        return 0.0
    if abs(growth) < 1e-12:
        return level * HORIZON_DAYS
    return level * (math.exp(growth * HORIZON_DAYS) - 1.0) / (math.exp(growth) - 1.0)


def analyse(game):
    """Score one game. Returns None when a hard filter excludes it."""
    visits = game.get("visits", 0) or 0
    if visits >= ELIGIBLE_VISITS:
        return None
    if (game.get("days_since_release", 0) or 0) > MAX_AGE_DAYS:
        return None

    daily = [max(0, int(v)) for v in (game.get("daily_visits") or [])]
    if not daily:
        return None
    n = len(daily)
    half = n // 2

    # Hard filter: last-day spike (one-day wonder that fades within days).
    prev = daily[-2] if n >= 2 else 0
    last = daily[-1]
    if prev > 0 and last >= SPIKE_RATIO * prev:
        return None
    # Hard filter: last two days dwarf everything before them.
    before = sum(daily[:-2]) if n >= 2 else 0
    if before > 0 and (daily[-2] + daily[-1]) >= BURST_RATIO * before:
        return None

    # Growth: log-linear slope of the first half, faded by the second half.
    first = daily[:half]
    second = daily[half:]
    early_points = sum(1 for v in first if v > 0)
    first_slope = log_slope(first)
    recent_slope = log_slope(second)

    if first_slope is None:
        # Too young for an early slope: fall back to the recent slope.
        growth = recent_slope if recent_slope is not None else 0.0
        cap = YOUNG_GROWTH_CAP
    else:
        growth = first_slope
        if recent_slope is not None:
            growth = min(growth, recent_slope + FADE_ALLOWANCE)
        cap = GROWTH_CAP if early_points >= MIN_EARLY_POINTS else YOUNG_GROWTH_CAP
    growth = min(growth, cap)

    # Daily level and 30-day projection vs the visits still needed for 100k.
    level = sum(daily[-3:]) / float(min(3, n))
    needed = max(1, BREAKOUT_VISITS - visits)
    projected = project_30d(level, growth)
    ratio = projected / needed

    # Log-score: projection, nudged by staying power and a clean jump.
    score = math.log(ratio) if ratio > 0 else -30.0
    fav_share = (game.get("favorites", 0) or 0) / float(max(1, visits))
    if fav_share > 0:
        score += FAV_WEIGHT * clamp(
            math.log(fav_share / FAV_BASELINE) / math.log(2.0), -1.0, 1.0
        )
    else:
        score -= FAV_WEIGHT
    session = game.get("avg_session_min", 0) or 0
    score += SESSION_WEIGHT * clamp(
        (session - SESSION_BASELINE) / SESSION_SPAN, -1.0, 1.0
    )
    if prev > 0:
        jump = last / float(prev)
        if JUMP_LOW <= jump <= JUMP_HIGH:
            score += JUMP_BONUS

    lottery = (
        math.log1p(game.get("favorites", 0) or 0)
        + math.log1p(level)
        + 0.1 * session
    )
    return {
        "id": str(game.get("id")),
        "score": score,
        "ratio": ratio,
        "lottery": lottery,
    }


def week_plan(games):
    """Drift of established games -> (empty week?, list length).

    Total drift is the established games' total daily visits averaged over
    the last 3 days vs the first 3 days; median drift is the median over
    established games of (second-half total / first-half total).  The
    median drift is what separates the week kinds on the practice weeks
    (viral >= 1.20, normal 1.00-1.03, quiet 0.92-0.97, no-breakout <= 0.87),
    while the half-sums total drift does not (a quiet week can out-drift a
    viral one).  Both drifts sit below their empty thresholds together
    only on no-breakout weeks (total <= 0.88, median <= 0.87 there, vs
    total >= 0.98 and median >= 0.92 on every breakout week).
    """
    totals_first3 = 0.0
    totals_last3 = 0.0
    per_game = []
    for g in games:
        if (g.get("visits", 0) or 0) < ELIGIBLE_VISITS:
            continue
        daily = [max(0, int(v)) for v in (g.get("daily_visits") or [])]
        if not daily:
            continue
        half = len(daily) // 2
        first = sum(daily[:half])
        second = sum(daily[half:])
        totals_first3 += sum(daily[:3])
        totals_last3 += sum(daily[-3:])
        if first > 0:
            per_game.append(second / float(first))
    if totals_first3 <= 0 or not per_game:
        return False, MAX_PICKS
    total_drift = totals_last3 / totals_first3
    med_drift = median(per_game)
    if total_drift < EMPTY_TOTAL_DRIFT and med_drift < EMPTY_MEDIAN_DRIFT:
        return True, 0
    if med_drift >= VIRAL_DRIFT:
        return False, 10
    if med_drift >= NORMAL_DRIFT:
        return False, 7
    if med_drift >= QUIET_DRIFT:
        return False, 5
    return False, 3


def rank(snapshot):
    games = snapshot.get("games") or []
    if not games:
        return []
    empty_week, list_len = week_plan(games)
    if empty_week:
        return []

    scored = []
    for g in games:
        try:
            row = analyse(g)
        except Exception:
            row = None
        if row is not None:
            scored.append(row)

    strong = [r for r in scored if r["ratio"] >= 1.0]
    strong.sort(key=lambda r: (-r["score"], r["id"]))
    picks = [r["id"] for r in strong[:list_len]]

    if len(picks) < list_len:
        picked = set(picks)
        rest = [r for r in scored if r["id"] not in picked]
        rest.sort(key=lambda r: (-r["lottery"], r["id"]))
        for r in rest:
            if len(picks) >= list_len:
                break
            picks.append(r["id"])
    return picks[:MAX_PICKS]


def run_file(in_path, out_path):
    try:
        with open(in_path, "r", encoding="utf-8") as f:
            snapshot = json.load(f)
    except Exception:
        snapshot = {"games": []}
    try:
        picks = rank(snapshot if isinstance(snapshot, dict) else {"games": []})
    except Exception:
        picks = []
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"ranked": picks}, f)


def main():
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    if os.path.isdir(in_dir):
        os.makedirs(out_dir, exist_ok=True)
        names = sorted(n for n in os.listdir(in_dir) if n.endswith(".in"))
        if names:
            for name in names:
                run_file(
                    os.path.join(in_dir, name),
                    os.path.join(out_dir, name[:-3] + ".out"),
                )
            return 0
    # Fallback: one snapshot on stdin, answer on stdout.
    try:
        snapshot = json.load(sys.stdin)
    except Exception:
        snapshot = {"games": []}
    try:
        picks = rank(snapshot if isinstance(snapshot, dict) else {"games": []})
    except Exception:
        picks = []
    json.dump({"ranked": picks}, sys.stdout)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
