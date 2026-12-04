#!/usr/bin/env python3
"""Undervisited Radar: rank the next Roblox breakout.

Reads one snapshot of game records and writes a ranked shortlist of the
eligible games (under 25,000 total visits) most likely to pass 100,000
total visits within the 30 days after the snapshot.

Usage (grader): main.py reads every *.in file in MAKEFUN_INPUT_DIR
(default /input) and writes the matching <id>.out into
MAKEFUN_OUTPUT_DIR (default /output). With no .in files it reads one
snapshot from stdin and writes the answer to stdout.

Pure standard library, no network, deterministic.

Method (see README for the full write-up):
  * Growth is measured on the FIRST half of the 14-day window. The last
    days are where one-day spikes land, so a slope fitted there is mostly
    spike noise; the early slope is the clean read on a game's latent
    growth rate (on the practice weeks it predicts the next 30 days far
    better than the recent slope). The rate actually used is also capped
    by what the second half still supports (recent slope + 0.05), so a
    game whose early burst has already faded does not keep projecting
    at its early rate.
  * Each game's daily level is projected 30 days forward at that growth
    rate (capped), and compared with the visits still needed to reach
    100,000. That ratio is the core score.
  * Favorites share and session length nudge the score up or down: they
    are the noisy public trace of staying power.
  * Hard filters remove games that never break out in practice: games
    older than 60 days, and games whose last two days are a spike (2.5x
    everything before them) rather than a trend.
  * The week's kind is read off the established games (25k+ visits):
    their total drift from the first to the last day of the window.
    A collapsing platform (drift < 0.88 and median drift < 0.85) means
    a no-breakout week, so the answer is the empty list. The same drift
    sets how many names to list: viral weeks get 10, normal 7, quiet 5,
    slow weeks 3. Listing more than the week can support only dilutes
    the score, because every extra pick past the breakout count widens
    the denominator. When too few games project to the target, the
    list is filled up to its target length with lottery tickets ranked
    by favorites share, session length and current level.
"""

import json
import math
import os
import sys

ELIGIBLE_MAX = 25000
TARGET_VISITS = 100000
HORIZON_DAYS = 30
MAX_PICKS = 10

# Growth-rate caps (per day, log scale). A young game with only a few
# days of history gets a much lower cap: a slope fitted on 2-4 points
# is mostly noise and would otherwise dominate the ranking.
GROWTH_CAP = 0.18
YOUNG_GROWTH_CAP = 0.10
OLD_AGE_CUTOFF = 60

# Quality weights in the log-score.
FAV_WEIGHT = 0.2
SESSION_WEIGHT = 0.3
ACCEL_BONUS = 0.4

# A pick must project to at least the target to be listed on its own
# merits; weaker names only ever fill a short list (see lottery fill).
MIN_PROJECTION = 1.0

# No-breakout gate: both drift measures must be this low.
DRIFT_SUM_GATE = 0.88
DRIFT_MEDIAN_GATE = 0.85

# List-length bands by established-game drift.
VIRAL_DRIFT = 1.3
NORMAL_DRIFT = 1.1
QUIET_DRIFT = 0.95


def log_slope(days):
    """Log-linear slope of daily visits over a slice of days.

    Returns None when fewer than three days have visits, so the caller
    knows the estimate does not exist instead of getting a junk zero.
    """
    points = [(i, math.log(v)) for i, v in enumerate(days) if v > 0]
    if len(points) < 3:
        return None
    n = len(points)
    mean_x = sum(p[0] for p in points) / n
    mean_y = sum(p[1] for p in points) / n
    denom = sum((p[0] - mean_x) ** 2 for p in points)
    if denom == 0:
        return None
    return sum((p[0] - mean_x) * (p[1] - mean_y) for p in points) / denom


def growth_factor(rate):
    """Sum of (1 + rate)^t for t = 1..30: the 30-day multiplier on the
    current daily level if the daily rate held for a month."""
    if rate <= 0:
        return float(HORIZON_DAYS)
    return (1.0 + rate) * (((1.0 + rate) ** HORIZON_DAYS) - 1.0) / rate


def median(values):
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        return 1.0
    mid = n // 2
    if n % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def week_drift(games):
    """Platform drift from the established games (25k+ visits).

    Returns (total drift, median per-game drift): the first uses the
    summed daily visits on the first and last day of the window, the
    second the median of each established game's own last/first ratio.
    Both are near 0.8 on no-breakout weeks, near 1.0 on quiet weeks,
    and 1.4+ on viral weeks in the practice data.
    """
    established = [g for g in games if _visits(g) >= ELIGIBLE_MAX]
    if not established:
        return 1.0, 1.0
    first_total = 0
    last_total = 0
    ratios = []
    for g in established:
        daily = _daily(g)
        if not daily:
            continue
        first_total += daily[0]
        last_total += daily[-1]
        if daily[0] > 0:
            ratios.append(daily[-1] / daily[0])
    total = last_total / first_total if first_total > 0 else 1.0
    return total, median(ratios)


def _visits(game):
    try:
        return int(game.get("visits", 0))
    except (TypeError, ValueError):
        return 0


def _daily(game):
    raw = game.get("daily_visits") or []
    out = []
    for v in raw:
        try:
            out.append(int(v))
        except (TypeError, ValueError):
            out.append(0)
    return out


def _number(game, key, default=0.0):
    try:
        return float(game.get(key, default))
    except (TypeError, ValueError):
        return default


def score_game(game):
    """Return (score, projection, lottery) for one eligible game, or
    None when the game is filtered out by a hard rule."""
    visits = _visits(game)
    if visits >= ELIGIBLE_MAX:
        return None
    age = _number(game, "days_since_release", 1)
    if age > OLD_AGE_CUTOFF:
        return None
    daily = _daily(game)
    if not daily:
        return None

    # Spike checks. A genuine grower reaches its last days through
    # intermediate values; a spike jumps straight there. The last day
    # alone is checked against the previous maximum, and the last two
    # days together against everything before them.
    prev_max = max(daily[:-1]) if len(daily) > 1 else 0
    last_spike = daily[-1] / prev_max if prev_max > 0 else 0.0
    if last_spike >= 4.0:
        return None
    if len(daily) > 2:
        before = max(daily[:-2])
        end_spike = max(daily[-2:]) / before if before > 0 else 0.0
        if end_spike >= 2.5:
            return None
    else:
        end_spike = 0.0

    # Growth from the first half of the window; a young game with too
    # few early points falls back to the whole window at a low cap.
    # The rate used is also capped by what the second half still
    # supports (recent slope + a small margin for noise): a game whose
    # early burst has already faded should not keep projecting at its
    # early rate. Backtest finding: the three names v1 listed on p01
    # were all fading growers, and this cap lifts p01 from 0.00 to
    # 0.30 and raises the mean breakout-week score from 0.48 to 0.54
    # with no practice case getting worse.
    half = len(daily) // 2
    early = log_slope(daily[:half]) if half >= 3 else None
    if early is None:
        rate = log_slope(daily)
        cap = YOUNG_GROWTH_CAP
    else:
        rate = early
        cap = GROWTH_CAP
        recent = log_slope(daily[half:]) if len(daily) - half >= 3 else None
        if recent is not None:
            rate = min(rate, recent + 0.05)
    if rate is None:
        rate = 0.0
    rate = min(max(rate, 0.0), cap)

    level = sum(daily[-3:]) / float(min(3, len(daily)))
    need = TARGET_VISITS - visits
    projection = level * growth_factor(rate) / need if need > 0 else 0.0

    favorites = _number(game, "favorites", 0)
    fav_share = favorites / visits if visits > 0 else 0.0
    session = _number(game, "avg_session_min", 13.0)
    score = math.log(max(projection, 1e-9))
    score += FAV_WEIGHT * math.log(max(fav_share, 1e-4) / 0.05)
    score += SESSION_WEIGHT * math.log(max(session, 0.1) / 13.0)
    if 1.5 <= last_spike < 2.5:
        # A last day 1.5-2.5x the previous maximum is a recent
        # acceleration, not a spike: those games break out often.
        score += ACCEL_BONUS
    # Lottery score: for filling a short list when too few games
    # project to the target on their own merits. Flat games can still
    # ignite after the snapshot, and when they do they tend to be the
    # young, well-liked, long-session ones, so rank the leftovers by
    # favorites share, session length and current level.
    need_per_day = need / float(HORIZON_DAYS) if need > 0 else 1.0
    level_ratio = level / need_per_day if need_per_day > 0 else 0.0
    lottery = math.log(max(fav_share, 1e-4) / 0.05)
    lottery += math.log(max(session, 0.1) / 13.0)
    lottery += 0.5 * math.log(level_ratio + 0.05)
    if age <= 5:
        lottery += 0.3
    return score, projection, lottery


def rank_snapshot(snapshot):
    """Return the ranked list of game ids for one snapshot dict."""
    games = snapshot.get("games") or []
    if not isinstance(games, list):
        return []
    drift_total, drift_median = week_drift(games)
    if drift_total < DRIFT_SUM_GATE and drift_median < DRIFT_MEDIAN_GATE:
        return []

    scored = []
    for game in games:
        try:
            gid = str(game.get("id"))
        except (AttributeError, TypeError):
            continue
        result = score_game(game)
        if result is None:
            continue
        score, projection, lottery = result
        scored.append((gid, score, projection, lottery, game))
    if not scored:
        return []

    if drift_total >= VIRAL_DRIFT:
        limit = 10
    elif drift_total >= NORMAL_DRIFT:
        limit = 7
    elif drift_total >= QUIET_DRIFT:
        limit = 5
    else:
        limit = 3

    scored.sort(key=lambda item: (-item[1], item[0]))
    strong = [item for item in scored if item[2] >= MIN_PROJECTION]
    picks = [item[0] for item in strong[:limit]]
    if len(picks) < limit:
        # Too few games project to the target: fill the list up to its
        # target length with the best lottery tickets. While the list
        # is shorter than the week's breakout count the denominator is
        # fixed, so any pick with a positive breakout chance helps.
        # A game with no visits at all in the last three days is not
        # a ticket, it is a dead game, so it never fills a slot.
        rest = [
            item
            for item in scored
            if item[0] not in picks and _level(item[4]) > 0
        ]
        rest.sort(key=lambda item: (-item[3], item[0]))
        picks.extend(item[0] for item in rest[: limit - len(picks)])
    return picks


def _level(game):
    daily = _daily(game)
    if not daily:
        return 0
    return sum(daily[-3:]) / float(min(3, len(daily)))


def answer_for_text(text):
    """Parse one snapshot document and return the answer JSON text."""
    try:
        snapshot = json.loads(text)
    except (ValueError, TypeError):
        return '{"ranked": []}\n'
    if not isinstance(snapshot, dict):
        return '{"ranked": []}\n'
    try:
        ranked = rank_snapshot(snapshot)
    except Exception:
        ranked = []
    return json.dumps({"ranked": ranked}, separators=(",", ":")) + "\n"


def main(argv):
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    try:
        names = sorted(
            name for name in os.listdir(in_dir) if name.endswith(".in")
        )
    except OSError:
        names = []
    if names:
        os.makedirs(out_dir, exist_ok=True)
        for name in names:
            in_path = os.path.join(in_dir, name)
            out_path = os.path.join(out_dir, name[:-3] + ".out")
            try:
                with open(in_path, "r", encoding="utf-8") as handle:
                    text = handle.read()
            except OSError:
                text = ""
            with open(out_path, "w", encoding="utf-8") as handle:
                handle.write(answer_for_text(text))
        return 0
    data = sys.stdin.read()
    sys.stdout.write(answer_for_text(data))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
