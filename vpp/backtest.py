"""Walk-forward backtest of the fleet on real GB prices.

Strategies (all trade the same fleet with the same MILP and risk engine):
  persistence   - optimise on yesterday's prices (industry naive baseline)
  forecast_raw  - optimise on the quantile model's P50 as-is
  forecast      - P50 with spread calibration (production strategy)
  perfect       - optimise on actual prices (theoretical ceiling)
Capture rate = strategy P&L / perfect-foresight P&L.

Phase 1 (slow, cached): walk-forward forecasts, retrained weekly, never seeing the forecast day.
Phase 2 (fast): run each strategy through optimiser -> risk gate -> settlement, carrying SoC and SoH.

Usage: python -m vpp.backtest --start 2025-12-01 --end 2026-12-01 --train-days 120
"""
from __future__ import annotations

import argparse
import json
import pathlib
import time
from datetime import date

import numpy as np
import pandas as pd

from .assets import HealthState, default_fleet
from .data import load_prices
from .forecast import SPD, QuantileForecaster, conformal_band, pinball, spread_calibrate
from .optimize import DT, optimise_fleet, settle
from .risk import RiskLimits, check

OUT = pathlib.Path(__file__).resolve().parent.parent / "results"
STRATEGIES = ("persistence", "forecast_raw", "forecast", "perfect")


def walk_forward_forecasts(prices: pd.Series, test_days: list, retrain_every: int, cache: pathlib.Path) -> pd.DataFrame:
    if cache.exists():
        return pd.read_parquet(cache)
    frames, model, t0 = [], None, time.time()
    for i, day in enumerate(test_days):
        hist = prices[prices.index < day]
        if model is None or i % retrain_every == 0:
            model = QuantileForecaster().fit(hist)
        frames.append(model.predict_day(hist, day))
        if i % 20 == 0:
            print(f"[{time.time() - t0:6.0f}s] forecast {day.date()}", flush=True)
    fc = pd.concat(frames)
    fc.to_parquet(cache)
    return fc


def run(start: date, end: date, train_days: int, retrain_every: int = 7, grid_cap: float = 250.0) -> dict:
    prices = load_prices(start, end)
    fleet = default_fleet()
    days = sorted(set(prices.index.floor("D")))
    test_days = [d for d in days[train_days:] if len(prices[d:d + pd.Timedelta(minutes=1410)]) == SPD]
    limits = RiskLimits(grid_cap_mw=grid_cap)
    OUT.mkdir(exist_ok=True)
    fc_all = walk_forward_forecasts(prices, test_days, retrain_every,
                                    OUT / f"forecasts_{start}_{end}_{train_days}.parquet")

    soc = {k: np.array([0.5 * b.energy_mwh for b in fleet]) for k in STRATEGIES}
    health = {k: [HealthState() for _ in fleet] for k in STRATEGIES}
    rows, fc_rows, residuals = [], [], []

    for day in test_days:
        hist = prices[prices.index < day]
        actual = prices[day:day + pd.Timedelta(minutes=1410)].to_numpy()
        fc = fc_all[day:day + pd.Timedelta(minutes=1410)]
        p50 = fc["p50"].to_numpy()
        # Conformal band from the last 28 days of out-of-sample residuals (no look-ahead: only past days).
        band = conformal_band(p50, np.concatenate(residuals[-28:]) if residuals else np.array([]))
        p10, p90 = band if band else (fc["p10"].to_numpy(), fc["p90"].to_numpy())
        persistence = hist.iloc[-SPD:].to_numpy()

        inputs = {"persistence": persistence, "forecast_raw": p50,
                  "forecast": spread_calibrate(p50, hist.to_numpy()), "perfect": actual}
        rec = {"day": day.date().isoformat(), "spread": float(actual.max() - actual.min()),
               "mean_price": float(actual.mean())}
        for k, plan_prices in inputs.items():
            sched = optimise_fleet(plan_prices, fleet, soc0=soc[k], grid_cap_mw=grid_cap, time_limit=10)
            decision = check(sched, fleet, p10, p50, p90, data_age_min=30, limits=limits)
            pnl, mwh = 0.0, 0.0
            if decision.approved:
                pnl = settle(sched, actual)
                soc[k] = sched.soc[:, -1]
                mwh = float(sched.discharge.sum() * DT)
                for b, bat in enumerate(fleet):
                    health[k][b].update(bat, float(sched.discharge[b].sum() * DT),
                                        float(sched.soc[b].mean() / bat.energy_mwh), 1)
            rec[f"{k}_pnl"], rec[f"{k}_mwh"], rec[f"{k}_approved"] = pnl, mwh, decision.approved
        rows.append(rec)
        fc_rows.append({"day": rec["day"], "mae_p50": float(np.mean(np.abs(actual - p50))),
                        "mae_persistence": float(np.mean(np.abs(actual - persistence))),
                        "pinball_p10": pinball(actual, p10, 0.1), "pinball_p90": pinball(actual, p90, 0.9),
                        "coverage_80": float(np.mean((actual >= p10) & (actual <= p90))),
                        "coverage_80_raw": float(np.mean((actual >= fc["p10"]) & (actual <= fc["p90"]))),
                        "conformal": band is not None})
        residuals.append(actual - p50)

    df, fcd = pd.DataFrame(rows), pd.DataFrame(fc_rows)
    total_mw, total_mwh, n = sum(b.power_mw for b in fleet), sum(b.energy_mwh for b in fleet), len(df)
    summary = {"days": n, "fleet_mw": total_mw, "fleet_mwh": total_mwh, "data_start": str(start), "data_end": str(end),
               "period": f"{df['day'].iloc[0]} .. {df['day'].iloc[-1]}", "strategies": {}}
    for k in STRATEGIES:
        pnl = df[f"{k}_pnl"].sum()
        summary["strategies"][k] = {
            "pnl_gbp": round(pnl), "gbp_per_mw_year": round(pnl / total_mw * 365 / n),
            "capture_rate": round(pnl / df["perfect_pnl"].sum(), 3),
            "cycles_per_day": round(df[f"{k}_mwh"].sum() / total_mwh / n, 2),
            "days_blocked_by_risk": int((~df[f"{k}_approved"]).sum()),
            "fleet_soh_end": round(float(np.mean([h.soh for h in health[k]])), 4),
        }
    cal = fcd[fcd["conformal"]]
    summary["forecast"] = {"mae_p50": round(fcd["mae_p50"].mean(), 2),
                           "mae_persistence": round(fcd["mae_persistence"].mean(), 2),
                           "skill_vs_persistence": round(1 - fcd["mae_p50"].mean() / fcd["mae_persistence"].mean(), 3),
                           "p10_p90_coverage_raw": round(cal["coverage_80_raw"].mean(), 3),
                           "p10_p90_coverage": round(cal["coverage_80"].mean(), 3)}
    df.to_csv(OUT / "daily.csv", index=False)
    fcd.to_csv(OUT / "forecast.csv", index=False)
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2))
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2025-12-01")
    ap.add_argument("--end", default="2026-12-01")
    ap.add_argument("--train-days", type=int, default=120)
    a = ap.parse_args()
    print(json.dumps(run(date.fromisoformat(a.start), date.fromisoformat(a.end), a.train_days), indent=2))
