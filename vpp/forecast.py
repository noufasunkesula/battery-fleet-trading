"""Probabilistic day-ahead price forecast (P10 / P50 / P90).

Quantile gradient boosting on lag + calendar features. A forecast for day D uses only data up to the
end of day D-1, so walk-forward backtests have no look-ahead leakage.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

QUANTILES = (0.1, 0.5, 0.9)
SPD = 48  # settlement periods per day


def _features(prices: pd.Series) -> pd.DataFrame:
    """Features for each period t, built only from information available before t's day starts."""
    df = pd.DataFrame(index=prices.index)
    daily_lag = prices.shift(SPD)                    # same period yesterday (known at end of D-1)
    df["lag_1d"] = daily_lag
    df["lag_2d"] = prices.shift(2 * SPD)
    df["lag_7d"] = prices.shift(7 * SPD)
    # Statistics of the whole previous day, broadcast to every period of day D.
    day = prices.index.floor("D")
    prev_day = prices.groupby(day).agg(["mean", "std", "min", "max"]).shift(1)
    for c in prev_day.columns:
        df[f"prev_{c}"] = prev_day[c].reindex(day).to_numpy()
    df["lag_1d_rel"] = df["lag_1d"] - df["prev_mean"]
    df["sp"] = prices.index.hour * 2 + prices.index.minute // 30
    df["dow"] = prices.index.day_of_week
    df["month"] = prices.index.month
    return df


class QuantileForecaster:
    def __init__(self, max_iter: int = 300, learning_rate: float = 0.05):
        self.models = {q: HistGradientBoostingRegressor(loss="quantile", quantile=q, max_iter=max_iter,
                                                        learning_rate=learning_rate, max_leaf_nodes=31,
                                                        categorical_features=[9, 10], random_state=7)
                       for q in QUANTILES}

    def fit(self, prices: pd.Series) -> "QuantileForecaster":
        X = _features(prices)
        ok = X.notna().all(axis=1)
        for m in self.models.values():
            m.fit(X[ok], prices[ok])
        return self

    def predict_day(self, history: pd.Series, day: pd.Timestamp) -> pd.DataFrame:
        """Forecast the 48 periods of `day` using `history` (must end before `day`)."""
        idx = pd.date_range(day, periods=SPD, freq="30min", tz=history.index.tz)
        history = history[history.index < idx[0]]          # live: today may be partially observed
        ext = pd.concat([history, pd.Series(np.nan, index=idx)])
        X = _features(ext).loc[idx]
        out = pd.DataFrame({f"p{int(q * 100)}": m.predict(X) for q, m in self.models.items()}, index=idx)
        # Enforce monotone quantiles.
        out[["p10", "p50", "p90"]] = np.sort(out[["p10", "p50", "p90"]].to_numpy(), axis=1)
        return out


def pinball(y: np.ndarray, q_pred: np.ndarray, q: float) -> float:
    d = y - q_pred
    return float(np.mean(np.maximum(q * d, (q - 1) * d)))


def conformal_band(p50: np.ndarray, recent_residuals: np.ndarray, lo: float = 0.1, hi: float = 0.9) -> tuple:
    """Split-conformal P10/P90: add empirical residual quantiles (actual - P50) from recent out-of-sample days."""
    if len(recent_residuals) < SPD * 7:
        return None
    return p50 + np.quantile(recent_residuals, lo), p50 + np.quantile(recent_residuals, hi)


def spread_calibrate(p50: np.ndarray, history: np.ndarray, days: int = 7, cap: float = 3.0) -> np.ndarray:
    """Quantile regression shrinks P50 towards the mean, which hides arbitrage spreads from the optimiser.
    Rescale the intraday shape so its spread matches recently realised intraday volatility."""
    recent = history[-days * SPD:].reshape(days, SPD)
    realised = float(np.mean(recent.std(axis=1)))
    predicted = float(p50.std())
    if predicted < 1e-6:
        return p50
    k = float(np.clip(realised / predicted, 1.0, cap))
    return p50.mean() + (p50 - p50.mean()) * k
