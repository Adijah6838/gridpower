from datetime import datetime, timedelta, timezone
from app.services.forecast import run, metrics

T0 = datetime(2026, 11, 1, tzinfo=timezone.utc)


def series(vals):
    return [(T0 + timedelta(hours=i), v) for i, v in enumerate(vals)]


def test_moving_average_constant():
    p, _ = run("MOVING_AVERAGE", series([10] * 30), 3, {"window": 5})
    assert [v for _, v in p] == [10, 10, 10]


def test_exp_smoothing_constant():
    p, _ = run("EXP_SMOOTHING", series([5] * 10), 2)
    assert all(abs(v - 5) < 1e-9 for _, v in p)


def test_baseline_repeats_daily_pattern():
    vals = [i % 24 for i in range(24 * 7)]
    p, _ = run("HISTORICAL_BASELINE", series(vals), 24)
    assert [round(v) for _, v in p] == [i % 24 for i in range(24)]


def test_metrics_known_values():
    m = metrics({1: 12.0, 2: 8.0}, {1: 10.0, 2: 10.0})
    assert m["mae"] == 2.0 and m["rmse"] == 2.0 and abs(m["mape"] - 20.0) < 1e-9


def test_mape_zero_denominator_skipped():
    m = metrics({1: 5.0, 2: 12.0}, {1: 0.0, 2: 10.0})
    assert m["mape_skipped_zero"] == 1 and abs(m["mape"] - 20.0) < 1e-9
    assert metrics({1: 5.0}, {1: 0.0})["mape"] is None


def test_reproducible():
    s = series([float(i % 7) for i in range(100)])
    assert run("EXP_SMOOTHING", s, 5, {"alpha": 0.5}) == run("EXP_SMOOTHING", s, 5, {"alpha": 0.5})