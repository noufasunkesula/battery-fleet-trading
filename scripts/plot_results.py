"""Backtest charts (dark, 2x, LinkedIn-ready) from results/*.csv.

  media/results-cumulative-pnl.png  cumulative fleet P&L by strategy
  media/results-sample-day.png      one volatile day: forecast band vs. actual, and the fleet's dispatch

Usage: python -m scripts.plot_results
"""
from __future__ import annotations

import json
import pathlib

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from vpp.assets import default_fleet  # noqa: E402
from vpp.data import load_prices  # noqa: E402
from vpp.forecast import QuantileForecaster  # noqa: E402
from vpp.optimize import optimise_fleet  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
RES, MEDIA = ROOT / "results", ROOT / "media"
BG, TXT, SUB, GRID = "#0B0F19", "#E6EDF3", "#8B949E", "#1F2633"
C = {"forecast": "#338ced", "persistence": "#e76624", "perfect": "#00a888"}   # validated on #0B0F19
NAMES = {"forecast": "Quantile forecast + MILP", "persistence": "Persistence + MILP", "perfect": "Perfect foresight"}

plt.rcParams.update({"font.family": "DejaVu Sans", "text.color": TXT, "axes.labelcolor": SUB, "xtick.color": SUB,
                     "ytick.color": SUB, "axes.edgecolor": GRID, "figure.facecolor": BG, "axes.facecolor": BG})


def _style(ax):
    ax.grid(axis="y", color=GRID, lw=1)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.tick_params(length=0)


def cumulative(summary: dict) -> None:
    df = pd.read_csv(RES / "daily.csv", parse_dates=["day"])
    fig, ax = plt.subplots(figsize=(12, 6.2), dpi=200)
    _style(ax)
    ends = []
    for k in ("perfect", "forecast", "persistence"):
        y = df[f"{k}_pnl"].cumsum() / 1e6
        ax.plot(df["day"], y, color=C[k], lw=2.2, ls="--" if k == "perfect" else "-")
        ends.append((y.iloc[-1], k))
    # direct labels at line ends, nudged apart
    ends.sort()
    last = -1e9
    for v, k in ends:
        yv = max(v, last + 0.06 * ends[-1][0])
        last = yv
        st = summary["strategies"][k]
        ax.annotate(f"{NAMES[k]}\n£{v:.2f}M · £{st['gbp_per_mw_year']:,}/MW/yr",
                    (df["day"].iloc[-1], v), xytext=(df["day"].iloc[-1] + pd.Timedelta(days=4), yv),
                    color=TXT, fontsize=10, va="center")
    ax.set_xlim(df["day"].iloc[0], df["day"].iloc[-1] + pd.Timedelta(days=75))
    ax.set_ylabel("Cumulative fleet P&L (£M, before wear)")
    fs = summary["forecast"]
    fig.text(0.06, 0.95, "290 MW / 500 MWh battery fleet trading real GB wholesale prices",
             fontsize=17, fontweight="bold", color=TXT)
    fig.text(0.06, 0.905, f"Walk-forward backtest {summary['period']} · forecast captures "
             f"{summary['strategies']['forecast']['capture_rate'] * 100:.0f}% of perfect foresight · "
             f"forecast MAE £{fs['mae_p50']}/MWh vs persistence £{fs['mae_persistence']}/MWh",
             fontsize=11, color=SUB)
    fig.subplots_adjust(top=0.85, left=0.07, right=0.98, bottom=0.08)
    fig.savefig(MEDIA / "results-cumulative-pnl.png", facecolor=BG)
    plt.close(fig)


def sample_day() -> None:
    df = pd.read_csv(RES / "daily.csv", parse_dates=["day"])
    day = pd.Timestamp(df.loc[df["spread"].idxmax(), "day"]).tz_localize("UTC")
    prices = load_prices(pd.Timestamp(summary_start()).date(), pd.Timestamp(summary_end()).date())
    hist = prices[prices.index < day]
    actual = prices[(prices.index >= day) & (prices.index < day + pd.Timedelta(days=1))]
    fc = QuantileForecaster().fit(hist).predict_day(hist, day)
    fleet = default_fleet()
    sched = optimise_fleet(fc["p50"].to_numpy(), fleet, grid_cap_mw=250)
    t = np.arange(48) / 2

    fig, (a1, a2) = plt.subplots(2, 1, figsize=(12, 7.4), dpi=200, sharex=True, gridspec_kw={"height_ratios": [3, 2]})
    for a in (a1, a2):
        _style(a)
    a1.fill_between(t, fc["p10"], fc["p90"], color=C["forecast"], alpha=0.22, lw=0)
    a1.plot(t, fc["p50"], color=C["forecast"], lw=2)
    a1.plot(t, actual.to_numpy(), color=TXT, lw=2)
    a1.annotate("Actual price", (t[-1], actual.iloc[-1]), xytext=(4, 0), textcoords="offset points", color=TXT,
                fontsize=10, va="center")
    a1.annotate("Forecast P50\n(band = P10–P90)", (t[-1], fc["p50"].iloc[-1]), xytext=(4, -18), textcoords="offset points",
                color=SUB, fontsize=10, va="center")
    a1.set_ylabel("£/MWh")
    net = sched.net
    a2.bar(t, np.where(net > 0, net, 0), width=0.42, color=C["perfect"], align="edge")
    a2.bar(t, np.where(net < 0, net, 0), width=0.42, color=C["persistence"], align="edge")
    a2.axhline(0, color=SUB, lw=1)
    a2.text(0.2, net.max() * 0.85 if net.max() > 0 else 50, "Discharge / sell", color=TXT, fontsize=10)
    a2.text(0.2, net.min() * 0.85 if net.min() < 0 else -50, "Charge / buy", color=TXT, fontsize=10)
    a2.set_ylabel("Fleet net MW")
    a2.set_xlabel("Hour of day (UTC)")
    a2.set_xlim(0, 26.5)
    a2.set_xticks(range(0, 25, 3))
    fig.text(0.06, 0.955, f"Most volatile day in the backtest: {day:%d %b %Y}", fontsize=17, fontweight="bold")
    fig.text(0.06, 0.92, "The optimiser plans on the day-ahead P50 forecast: charge into the trough, discharge into the "
             "evening peak, within power, SoC, cycle and grid limits", fontsize=11, color=SUB)
    fig.subplots_adjust(top=0.88, left=0.08, right=0.98, bottom=0.08, hspace=0.08)
    fig.savefig(MEDIA / "results-sample-day.png", facecolor=BG)
    plt.close(fig)


def summary_start():
    return json.loads((RES / "summary.json").read_text()).get("data_start", "2025-12-01")


def summary_end():
    return json.loads((RES / "summary.json").read_text()).get("data_end", "2026-12-01")


if __name__ == "__main__":
    MEDIA.mkdir(exist_ok=True)
    s = json.loads((RES / "summary.json").read_text())
    cumulative(s)
    sample_day()
    print("wrote", *sorted(p.name for p in MEDIA.glob("results-*.png")))
