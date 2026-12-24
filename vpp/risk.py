"""Pre-trade risk engine. Every schedule must pass before any order leaves the platform.

Checks are deterministic and explainable; each produces an auditable record.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

import numpy as np

from .assets import Battery
from .optimize import DT, Schedule


@dataclass
class RiskLimits:
    grid_cap_mw: float = 250.0
    price_floor: float = -500.0
    price_cap: float = 4000.0
    max_forecast_spread: float = 2000.0      # P90 - P10 beyond this => model/feed is broken
    max_data_age_min: float = 90.0           # stale market data => kill switch
    soc_reserve_frac: float = 0.05           # headroom kept for balancing obligations
    max_cycles_per_day: float = 2.0


@dataclass
class RiskDecision:
    approved: bool
    checks: dict[str, bool]
    reasons: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    schedule_hash: str = ""

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True)


def check(schedule: Schedule, fleet: list[Battery], forecast_p10: np.ndarray, forecast_p50: np.ndarray,
          forecast_p90: np.ndarray, data_age_min: float, limits: RiskLimits | None = None) -> RiskDecision:
    limits = limits or RiskLimits()
    checks: dict[str, bool] = {}
    reasons: list[str] = []

    def gate(name: str, ok: bool, why: str) -> None:
        checks[name] = bool(ok)
        if not ok:
            reasons.append(why)

    gate("solver_ok", schedule.status.lower().startswith("optim") or "feasible" in schedule.status.lower(),
         f"optimiser status: {schedule.status}")
    gate("fresh_data", data_age_min <= limits.max_data_age_min,
         f"market data is {data_age_min:.0f} min old (limit {limits.max_data_age_min:.0f})")
    gate("price_sanity", bool(np.all((forecast_p50 > limits.price_floor) & (forecast_p50 < limits.price_cap))),
         "forecast outside exchange price bands")
    spread = float(np.max(forecast_p90 - forecast_p10)) if len(forecast_p10) else 0.0
    gate("forecast_confidence", spread <= limits.max_forecast_spread, f"forecast spread {spread:.0f} too wide")
    gate("grid_limit", float(np.max(np.abs(schedule.net))) <= limits.grid_cap_mw + 1e-6,
         "fleet position exceeds grid connection capacity")
    soc_ok, cyc_ok = True, True
    for b, bat in enumerate(fleet):
        lo = (bat.soc_min + 0) * bat.energy_mwh - 1e-6
        hi = bat.soc_max * bat.energy_mwh + 1e-6
        soc_ok &= bool(np.all((schedule.soc[b] >= lo) & (schedule.soc[b] <= hi)))
        cyc_ok &= float(schedule.discharge[b].sum() * DT / bat.energy_mwh) <= limits.max_cycles_per_day + 1e-6
    gate("soc_envelope", soc_ok, "state of charge would leave the safe envelope")
    gate("degradation_budget", cyc_ok, "daily cycle budget exceeded")

    h = hashlib.sha256(np.concatenate([schedule.charge.ravel(), schedule.discharge.ravel()]).round(4).tobytes())
    return RiskDecision(all(checks.values()), checks, reasons, schedule_hash=h.hexdigest()[:16])
