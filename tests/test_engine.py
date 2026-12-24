import numpy as np
import pandas as pd
import pytest

from vpp.assets import Battery, default_fleet
from vpp.forecast import SPD, QuantileForecaster, _features
from vpp.optimize import DT, optimise_fleet, settle
from vpp.risk import RiskLimits, check

PRICES = np.array([40.0] * 12 + [20.0] * 12 + [60.0] * 12 + [150.0] * 12)  # cheap midday, peak evening


@pytest.fixture
def fleet():
    return [Battery("a", 10, 20), Battery("b", 5, 5)]


def test_buys_low_sells_high(fleet):
    s = optimise_fleet(PRICES, fleet)
    assert s.objective > 0
    assert s.charge[:, 12:24].sum() > 0 and s.discharge[:, 36:].sum() > 0
    assert settle(s, PRICES) > 0


def test_physical_constraints(fleet):
    s = optimise_fleet(PRICES, fleet)
    for b, bat in enumerate(fleet):
        assert np.all(s.charge[b] <= bat.power_mw + 1e-6)
        assert np.all(s.discharge[b] <= bat.power_mw + 1e-6)
        assert np.all(s.soc[b] >= bat.soc_min * bat.energy_mwh - 1e-6)
        assert np.all(s.soc[b] <= bat.soc_max * bat.energy_mwh + 1e-6)
        assert not np.any((s.charge[b] > 1e-6) & (s.discharge[b] > 1e-6)), "simultaneous charge/discharge"
        assert s.discharge[b].sum() * DT <= bat.max_cycles_per_day * bat.energy_mwh + 1e-6
        assert s.soc[b, -1] >= 0.5 * bat.energy_mwh - 1e-6   # ends where it started


def test_grid_cap_respected():
    s = optimise_fleet(PRICES, default_fleet(), grid_cap_mw=100)
    assert np.max(np.abs(s.net)) <= 100 + 1e-6


def test_flat_prices_do_nothing(fleet):
    s = optimise_fleet(np.full(48, 50.0), fleet)   # spread can't beat losses + wear
    assert s.discharge.sum() < 1e-6


def test_forecast_has_no_lookahead():
    idx = pd.date_range("2026-01-01", periods=SPD * 10, freq="30min", tz="UTC")
    p = pd.Series(np.arange(len(idx), dtype=float), index=idx)
    p2 = p.copy()
    p2.iloc[-SPD:] = 1e6                          # change only the last day's actuals
    f1, f2 = _features(p).iloc[-SPD:], _features(p2).iloc[-SPD:]
    pd.testing.assert_frame_equal(f1, f2)         # features for day D must not see day D


def test_forecaster_runs_and_quantiles_ordered():
    idx = pd.date_range("2026-01-01", periods=SPD * 40, freq="30min", tz="UTC")
    rng = np.random.default_rng(0)
    p = pd.Series(50 + 30 * np.sin(np.arange(len(idx)) * 2 * np.pi / SPD) + rng.normal(0, 5, len(idx)), index=idx)
    m = QuantileForecaster(max_iter=50).fit(p)
    fc = m.predict_day(p, idx[-1].floor("D") + pd.Timedelta(days=1))
    assert len(fc) == SPD
    assert (fc["p10"] <= fc["p50"]).all() and (fc["p50"] <= fc["p90"]).all()


def test_risk_blocks_stale_data_and_wild_forecast(fleet):
    s = optimise_fleet(PRICES, fleet)
    ok = check(s, fleet, PRICES - 5, PRICES, PRICES + 5, data_age_min=10)
    assert ok.approved
    stale = check(s, fleet, PRICES - 5, PRICES, PRICES + 5, data_age_min=500)
    assert not stale.approved and not stale.checks["fresh_data"]
    wild = check(s, fleet, PRICES - 5, PRICES * 100, PRICES + 5, data_age_min=10)
    assert not wild.approved and not wild.checks["price_sanity"]


def test_risk_blocks_grid_breach(fleet):
    s = optimise_fleet(PRICES, fleet)
    d = check(s, fleet, PRICES, PRICES, PRICES, data_age_min=0, limits=RiskLimits(grid_cap_mw=1))
    assert not d.approved and not d.checks["grid_limit"]


def test_spread_calibration_widens_but_keeps_shape():
    from vpp.forecast import spread_calibrate
    hist = np.tile(np.r_[np.full(24, 20.0), np.full(24, 120.0)], 7)   # realised intraday std = 50
    p50 = np.r_[np.full(24, 60.0), np.full(24, 80.0)]                  # shrunk forecast, std = 10
    adj = spread_calibrate(p50, hist)
    assert np.isclose(adj.mean(), p50.mean())
    assert np.argmax(adj) == np.argmax(p50) and adj.std() > p50.std()
    assert adj.std() <= 3 * p50.std() + 1e-9                           # capped


def test_conformal_band_needs_history_and_covers():
    from vpp.forecast import conformal_band
    p50 = np.zeros(48)
    assert conformal_band(p50, np.zeros(10)) is None
    rng = np.random.default_rng(1)
    res = rng.normal(0, 10, 48 * 28)
    lo, hi = conformal_band(p50, res)
    cov = np.mean((rng.normal(0, 10, 10000)[:, None] >= lo[0]) & (rng.normal(0, 10, 10000)[:, None] <= hi[0]))
    assert 0.7 < cov < 0.9


def test_forecast_with_partially_observed_day():
    """Live runs: history ends mid-day; forecasting today and tomorrow must still yield 48 periods each."""
    idx = pd.date_range("2026-01-01", periods=SPD * 20 + 17, freq="30min", tz="UTC")
    p = pd.Series(50 + 10 * np.sin(np.arange(len(idx)) / 7.6), index=idx)
    m = QuantileForecaster(max_iter=30).fit(p)
    today = idx[-1].floor("D")
    assert len(m.predict_day(p, today)) == SPD
    assert len(m.predict_day(p, today + pd.Timedelta(days=1))) == SPD
