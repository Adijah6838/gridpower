import math
from collections import defaultdict
from datetime import timedelta

# series: list of (datetime, value) hourly, sorted. Missing hours are skipped (not zero-filled).


def moving_average(series, horizon, window=24):
    vals = [v for _, v in series][-window:]
    if not vals:
        return []
    m = sum(vals) / len(vals)
    last = series[-1][0]
    return [(last + timedelta(hours=i + 1), m) for i in range(horizon)]


def exp_smoothing(series, horizon, alpha=0.3):
    if not series:
        return []
    level = series[0][1]
    for _, v in series[1:]:
        level = alpha * v + (1 - alpha) * level
    last = series[-1][0]
    return [(last + timedelta(hours=i + 1), level) for i in range(horizon)]


def historical_baseline(series, horizon):
    # mean per (weekday, hour) from history; fall back to mean per hour, then global mean
    by_wh, by_h, allv = defaultdict(list), defaultdict(list), []
    for t, v in series:
        by_wh[(t.weekday(), t.hour)].append(v)
        by_h[t.hour].append(v)
        allv.append(v)
    if not allv:
        return []
    g = sum(allv) / len(allv)
    out, last = [], series[-1][0]
    for i in range(horizon):
        t = last + timedelta(hours=i + 1)
        xs = by_wh.get((t.weekday(), t.hour)) or by_h.get(t.hour)
        out.append((t, sum(xs) / len(xs) if xs else g))
    return out


METHODS = {
    "MOVING_AVERAGE": (moving_average, {"window": 24}),
    "EXP_SMOOTHING": (exp_smoothing, {"alpha": 0.3}),
    "HISTORICAL_BASELINE": (historical_baseline, {}),
}


def run(method, series, horizon, params=None):
    fn, defaults = METHODS[method]
    p = {**defaults, **(params or {})}
    return fn(series, horizon, **p), p


def metrics(pred, actual):
    """pred, actual: dict time->value. Only overlapping points are scored.
    MAPE skips points where actual == 0 and reports how many were skipped."""
    common = sorted(set(pred) & set(actual))
    n = len(common)
    if n == 0:
        return {"mae": None, "rmse": None, "mape": None, "n_points": 0, "mape_skipped_zero": 0}
    errs = [pred[t] - actual[t] for t in common]
    mae = sum(abs(e) for e in errs) / n
    rmse = math.sqrt(sum(e * e for e in errs) / n)
    pct = [abs(pred[t] - actual[t]) / abs(actual[t]) for t in common if actual[t] != 0]
    skipped = n - len(pct)
    mape = (sum(pct) / len(pct) * 100) if pct else None
    return {"mae": mae, "rmse": rmse, "mape": mape, "n_points": n, "mape_skipped_zero": skipped}