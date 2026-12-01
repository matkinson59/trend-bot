import numpy as np
import pandas as pd

import v8_backtest as v8


def prices(n=300, vols=(0.01, 0.002), seed=1):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2020-01-01", periods=n)
    r = rng.normal(0, vols, size=(n, len(vols)))
    return pd.DataFrame(100 * np.cumprod(1 + r, axis=0), index=idx, columns=["A", "B"][:len(vols)])


def test_scales_up_to_the_target_when_cash_allows():
    px = prices(vols=(0.01, 0.01))
    rows = pd.DataFrame({"A": 0.2, "B": 0.0}, index=px.index)
    w, k = v8.v8_targets(rows, px)
    vol_a = px["A"].pct_change().iloc[-126:].std() * np.sqrt(252)   # about 16%
    assert np.isclose(w["A"].iloc[-1], 0.10 / vol_a, rtol=1e-6)     # 10% / 16%: about 63% in A
    assert w.sum(axis=1).max() <= 1.0 + 1e-12


def test_never_above_100_percent():
    px = prices(vols=(0.002, 0.002))                                 # calm assets want far more than 100%
    rows = pd.DataFrame({"A": 0.3, "B": 0.2}, index=px.index)
    w, k = v8.v8_targets(rows, px)
    assert np.allclose(w.sum(axis=1), 1.0) and np.allclose(k, 2.0)


def test_scales_down_when_the_mix_runs_hot():
    px = prices(vols=(0.03, 0.03))                                   # about 48% a year
    rows = pd.DataFrame({"A": 0.5, "B": 0.0}, index=px.index)
    w, k = v8.v8_targets(rows, px)
    assert (k < 1).all() and (w["A"] < 0.5).all()


def test_empty_mix_is_all_cash():
    px = prices()
    rows = pd.DataFrame({"A": 0.0, "B": 0.0}, index=px.index)
    w, k = v8.v8_targets(rows, px)
    assert (w.values == 0).all()


def test_rows_without_126_days_of_history_are_dropped():
    px = prices()
    rows = pd.DataFrame({"A": 0.2, "B": 0.1}, index=px.index)
    w, k = v8.v8_targets(rows, px)
    assert len(w) == len(px) - 126 and w.index[0] == px.index[126]
