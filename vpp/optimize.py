"""Fleet arbitrage MILP (HiGHS via scipy.optimize.milp).

For each battery b and settlement period t (dt = 0.5 h):
    max  sum_t price_t * (d_bt - c_bt) * dt  -  deg_b * d_bt * dt
    s.t. s_bt = s_b,t-1 + eta_c c_bt dt - d_bt dt / eta_d          (SoC dynamics, MWh)
         c_bt <= P_b u_bt,  d_bt <= P_b (1 - u_bt),  u binary      (no simultaneous charge/discharge)
         soc_min E_b <= s_bt <= soc_max E_b
         s_b,T >= s_b,0                                            (end the day where we started)
         sum_t d_bt dt <= max_cycles E_b                            (daily degradation budget)
         |sum_b (d_bt - c_bt)| <= grid_cap                          (shared export/import limit)
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import sparse
from scipy.optimize import Bounds, LinearConstraint, milp

from .assets import Battery

DT = 0.5


@dataclass
class Schedule:
    charge: np.ndarray      # [B, T] MW
    discharge: np.ndarray   # [B, T] MW
    soc: np.ndarray         # [B, T] MWh (end of period)
    objective: float
    status: str

    @property
    def net(self) -> np.ndarray:   # [T] fleet net export MW (+ = selling)
        return (self.discharge - self.charge).sum(axis=0)


def optimise_fleet(prices: np.ndarray, fleet: list[Battery], soc0: np.ndarray | None = None,
                   grid_cap_mw: float | None = None, deg_scale: float = 1.0,
                   time_limit: float = 20.0, mip_gap: float = 1e-3) -> Schedule:
    prices = np.asarray(prices, dtype=float)
    T, B = len(prices), len(fleet)
    nv = 4 * T                         # per battery: c, d, s, u
    N = B * nv
    soc0 = np.array([0.5 * b.energy_mwh for b in fleet]) if soc0 is None else np.asarray(soc0, float)

    def idx(b, kind, t):
        return b * nv + {"c": 0, "d": 1, "s": 2, "u": 3}[kind] * T + t

    cost = np.zeros(N)
    lb, ub = np.zeros(N), np.zeros(N)
    integrality = np.zeros(N)
    rows, cols, vals, lo, hi = [], [], [], [], []
    r = 0

    def add(coefs, low, high):
        nonlocal r
        for c, v in coefs:
            rows.append(r)
            cols.append(c)
            vals.append(v)
        lo.append(low)
        hi.append(high)
        r += 1

    for b, bat in enumerate(fleet):
        deg = deg_scale * bat.degradation_cost_gbp_per_mwh()
        for t in range(T):
            ic, idd, is_, iu = idx(b, "c", t), idx(b, "d", t), idx(b, "s", t), idx(b, "u", t)
            cost[ic] = prices[t] * DT              # milp minimises: buying costs money
            cost[idd] = -(prices[t] - deg) * DT    # selling earns price minus wear
            ub[ic] = ub[idd] = bat.power_mw
            lb[is_], ub[is_] = bat.soc_min * bat.energy_mwh, bat.soc_max * bat.energy_mwh
            ub[iu] = 1
            integrality[iu] = 1
            prev = [(idx(b, "s", t - 1), -1.0)] if t else []
            rhs = soc0[b] if t == 0 else 0.0
            add([(is_, 1.0), (ic, -bat.eta_c * DT), (idd, DT / bat.eta_d)] + prev, rhs, rhs)
            add([(ic, 1.0), (iu, -bat.power_mw)], -np.inf, 0.0)
            add([(idd, 1.0), (iu, bat.power_mw)], -np.inf, bat.power_mw)
        add([(idx(b, "s", T - 1), 1.0)], soc0[b], np.inf)
        add([(idx(b, "d", t), DT) for t in range(T)], -np.inf, bat.max_cycles_per_day * bat.energy_mwh * T * DT / 24)

    if grid_cap_mw is not None:
        for t in range(T):
            coefs = [(idx(b, "d", t), 1.0) for b in range(B)] + [(idx(b, "c", t), -1.0) for b in range(B)]
            add(coefs, -grid_cap_mw, grid_cap_mw)

    A = sparse.csr_array((vals, (rows, cols)), shape=(r, N))
    res = milp(cost, constraints=LinearConstraint(A, lo, hi), bounds=Bounds(lb, ub), integrality=integrality,
               options={"time_limit": time_limit, "mip_rel_gap": mip_gap, "disp": False})
    if res.x is None:
        z = np.zeros((B, T))
        return Schedule(z, z.copy(), np.repeat(soc0[:, None], T, 1), 0.0, f"failed: {res.message}")
    x = res.x.reshape(B, 4, T)
    return Schedule(x[:, 0], x[:, 1], x[:, 2], -res.fun, res.message)


def settle(schedule: Schedule, actual_prices: np.ndarray) -> float:
    """Cash P&L of a schedule at actual prices (GBP), excluding wear cost."""
    return float(((schedule.discharge - schedule.charge) * DT * np.asarray(actual_prices)[None, :]).sum())
