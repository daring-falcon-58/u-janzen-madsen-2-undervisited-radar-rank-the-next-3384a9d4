#!/usr/bin/env python3
"""Modest Gauge -- rank the next Roblox breakout.

Reads one snapshot of Roblox game records and writes a ranked shortlist
(at most 10 ids) of the games under 25,000 total visits most likely to pass
100,000 visits within the following 30 days.

Method (fitted on the 12 public practice snapshots):
  * Per game, fit a log-linear growth slope to the first half of the
    14-day daily-visits window, capped by what the second half supports
    (recent slope + 0.05) and by a fade cap of 0.12/day.  Games with too
    few nonzero days in the first half (young launches) have no usable
    early slope, so their growth is the recent slope clamped to
    [0, 0.10]/day.
  * Project the daily level (mean of the last up-to-3 nonzero days)
    30 days forward as a geometric series and compare it with the visits
    still needed for 100k; the log of that ratio is the base score.
  * Nudge the log-score by staying power: +0.2 * log(favorites share /
    0.02) and +0.3 * log(session minutes / 5), each clipped to
    [-1, 1.5].  A last-day jump of 1.5x-2.5x over the mean of the three
    days before it earns +0.4.
  * Hard filters: released more than 60 days ago, a last-day spike of
    4x or more over the previous three days, or a last-two-days total
    of 2.5x or more of everything before it -- all excluded.  A spike
    is judged against the recent baseline, not the whole history, so a
    steadily climbing game is never mistaken for a spiker.
  * Week kind from the established games' (25k+ visits) drift between
    the two halves of the window, total and median: both drifts low
    means a week where nothing broke out, so answer [].  Otherwise the
    median drift sets the list length: viral 10, normal 7, quiet 3,
    slow 3.  (Quiet weeks carry only 2-4 breakouts, so a short list
    scores better than a padded one -- backtest finding.)
  * Strong picks need a projection ratio >= 1.0, best score first.
    Shortfalls are filled with lottery tickets, ranked by the same
    score, so a flat-at-snapshot game with strong staying power can
    still make the list.

Entrypoint contract: reads the case .in file from the directory named by
MAKEFUN_INPUT_DIR and writes the JSON answer ({"ranked": [...]}) to a
file of the same stem with a .out suffix in MAKEFUN_OUTPUT_DIR.  With
no env vars set it reads stdin and writes stdout.  Any unreadable or
malformed input yields an empty list.  Fully deterministic: no
randomness, no network, no clock.
"""

import json
import math
import os
import statistics
import sys

TARGET = 100000
ELIGIBLE_MAX = 25000
MAX_AGE = 60
GROWTH_CAP = 0.12
YOUNG_GROWTH_CAP = 0.10
FAV_WEIGHT = 0.2
SESSION_WEIGHT = 0.3
JUMP_BONUS = 0.4
SPIKE_CUTOFF = 4.0
TWO_DAY_CUTOFF = 2.5


def log_slope(values):
    """OLS slope of log(max(v, 1)) against day index, nonzero days only.

    Returns None when fewer than two nonzero days are present.
    """
    points = [(i, math.log(max(v, 1))) for i, v in enumerate(values) if v > 0]
    if len(points) < 2:
        return None
    n = len(points)
    mean_x = sum(p[0] for p in points) / n
    mean_y = sum(p[1] for p in points) / n
    denom = sum((p[0] - mean_x) ** 2 for p in points)
    if denom == 0:
        return 0.0
    return sum((p[0] - mean_x) * (p[1] - mean_y) for p in points) / denom


def project_30d(level, growth):
    """Sum of a geometric daily series over the next 30 days."""
    if level <= 0:
        return 0.0
    if growth == 0:
        return level * 30.0
    if growth > 0:
        return level * (math.exp(30.0 * growth) - 1.0) / (math.exp(growth) - 1.0)
    return level * (1.0 - math.exp(30.0 * growth)) / (1.0 - math.exp(growth))


def clip(value, low, high):
    return low if value < low else high if value > high else value


def score_game(game):
    """Return (score, ratio) for one eligible game, or None to exclude it."""
    try:
        visits = game["visits"]
        favorites = game["favorites"]
        session = game["avg_session_min"]
        age = game["days_since_release"]
        daily = list(game["daily_visits"])
    except (KeyError, TypeError, ValueError):
        return None
    if visits >= ELIGIBLE_MAX or age > MAX_AGE or not daily:
        return None
    nonzero = [v for v in daily if v > 0]
    if not nonzero:
        return None

    # Spike filters, judged against the recent baseline.
    prev3 = [v for v in daily[-4:-1] if v > 0]
    baseline = sum(prev3) / len(prev3) if prev3 else 0.0
    last = daily[-1]
    if baseline > 0 and last / baseline >= SPIKE_CUTOFF:
        return None
    rest = sum(daily[:-2])
    if rest > 0 and sum(daily[-2:]) >= TWO_DAY_CUTOFF * rest:
        return None

    half = len(daily) // 2
    first_half = daily[:half]
    second_half = daily[half:]
    early_points = sum(1 for v in first_half if v > 0)
    first_slope = log_slope(first_half)
    recent_slope = log_slope(second_half)

    if early_points < 4:
        # Young launch: no usable early slope; trust the recent slope
        # only up to a low cap, and never a negative (noisy) one.
        if recent_slope is None:
            growth = YOUNG_GROWTH_CAP
        else:
            growth = clip(recent_slope, 0.0, YOUNG_GROWTH_CAP)
    else:
        support = recent_slope + 0.05 if recent_slope is not None else GROWTH_CAP
        base = first_slope if first_slope is not None else 0.0
        growth = min(base, support, GROWTH_CAP)

    level = sum(nonzero[-3:]) / len(nonzero[-3:])
    projected = project_30d(level, growth)
    needed = TARGET - visits
    ratio = projected / needed if needed > 0 else 0.0

    fav_share = favorites / visits if visits > 0 else 0.0
    score = math.log(max(ratio, 1e-9))
    score += FAV_WEIGHT * clip(math.log(max(fav_share, 1e-4) / 0.02), -1.0, 1.5)
    score += SESSION_WEIGHT * clip(math.log(max(session, 0.1) / 5.0), -1.0, 1.5)
    if baseline > 0:
        jump = last / baseline
        if 1.5 <= jump < 2.5:
            score += JUMP_BONUS
    return score, ratio


def week_plan(games):
    """Return the list length for this snapshot, or 0 for a dead week."""
    established = [
        g for g in games
        if g.get("visits", 0) >= ELIGIBLE_MAX and len(g.get("daily_visits") or []) >= 14
    ]
    if not established:
        return 7
    first_total = sum(sum(g["daily_visits"][:7]) for g in established)
    second_total = sum(sum(g["daily_visits"][7:]) for g in established)
    total_drift = second_total / first_total if first_total > 0 else 1.0
    ratios = [
        sum(g["daily_visits"][7:]) / sum(g["daily_visits"][:7])
        for g in established
        if sum(g["daily_visits"][:7]) > 0
    ]
    median_drift = statistics.median(ratios) if ratios else 1.0
    if total_drift < 0.98 and median_drift < 0.88:
        return 0
    if median_drift >= 1.15:
        return 10
    if median_drift >= 0.99:
        return 7
    if median_drift >= 0.88:
        return 3
    return 3


def rank_snapshot(data):
    if not isinstance(data, dict):
        return []
    games = data.get("games")
    if not isinstance(games, list):
        return []
    length = week_plan(games)
    if length == 0:
        return []
    strong = []
    lottery = []
    for game in games:
        if not isinstance(game, dict) or "id" not in game:
            continue
        result = score_game(game)
        if result is None:
            continue
        score, ratio = result
        entry = (-score, str(game["id"]))
        if ratio >= 1.0:
            strong.append(entry)
        else:
            lottery.append(entry)
    strong.sort()
    lottery.sort()
    picks = [gid for _, gid in strong[:length]]
    for _, gid in lottery:
        if len(picks) >= length:
            break
        picks.append(gid)
    return picks


def read_input():
    """Return (text, stem) from MAKEFUN_INPUT_DIR or stdin."""
    input_dir = os.environ.get("MAKEFUN_INPUT_DIR")
    if input_dir:
        try:
            names = sorted(
                name for name in os.listdir(input_dir) if name.endswith(".in")
            )
        except OSError:
            names = []
        if names:
            path = os.path.join(input_dir, names[0])
            with open(path, "r", encoding="utf-8-sig") as handle:
                return handle.read(), os.path.splitext(names[0])[0]
    return sys.stdin.read(), None


def write_output(picks, stem):
    text = json.dumps({"ranked": picks})
    output_dir = os.environ.get("MAKEFUN_OUTPUT_DIR")
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
        name = (stem + ".out") if stem else "output.out"
        with open(os.path.join(output_dir, name), "w", encoding="utf-8") as handle:
            handle.write(text)
    else:
        sys.stdout.write(text + "\n")


def main():
    try:
        text, stem = read_input()
        data = json.loads(text)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        data = None
    try:
        picks = rank_snapshot(data)
    except Exception:
        picks = []
    write_output(picks, stem)


if __name__ == "__main__":
    main()
