"""GB wholesale prices from Elexon BMRS Market Index Data (half-hourly, GBP/MWh).

Public API, no key required. Results are cached as Parquet so backtests are reproducible offline.
"""
from __future__ import annotations

import pathlib
import time
from datetime import date, timedelta

import pandas as pd
import requests

API = "https://data.elexon.co.uk/bmrs/api/v1/balancing/pricing/market-index"
CACHE = pathlib.Path(__file__).resolve().parent.parent / "data"
PROVIDER = "APXMIDP"  # N2EX/EPEX GB half-hourly market index


def _fetch_window(start: date, end: date, session: requests.Session) -> pd.DataFrame:
    params = {
        "from": f"{start.isoformat()}T00:00Z",
        "to": f"{end.isoformat()}T00:00Z",
        "dataProviders": PROVIDER,
        "format": "json",
    }
    for attempt in range(5):
        r = session.get(API, params=params, timeout=60)
        if r.status_code == 200:
            return pd.DataFrame(r.json()["data"])
        time.sleep(2 ** attempt)
    r.raise_for_status()
    return pd.DataFrame()


def load_prices(start: date, end: date, refresh: bool = False) -> pd.Series:
    """Half-hourly GB prices indexed by UTC settlement-period start, [start, end)."""
    CACHE.mkdir(exist_ok=True)
    path = CACHE / f"gb_mid_{start}_{end}.parquet"
    if path.exists() and not refresh:
        return pd.read_parquet(path)["price"]

    frames, cur = [], start
    with requests.Session() as s:
        s.headers["User-Agent"] = "vpp-backtest/1.0"
        while cur < end:
            nxt = min(cur + timedelta(days=7), end)
            frames.append(_fetch_window(cur, nxt, s))
            cur = nxt
    df = pd.concat(frames, ignore_index=True)
    df["startTime"] = pd.to_datetime(df["startTime"], utc=True)
    s = (df.drop_duplicates("startTime").set_index("startTime")["price"].astype(float).sort_index())
    full = pd.date_range(pd.Timestamp(start, tz="UTC"), pd.Timestamp(end, tz="UTC"), freq="30min", inclusive="left")
    s = s.reindex(full)
    # MID occasionally reports 0-volume periods as 0.0 or gaps; fill short gaps by time interpolation.
    s = s.interpolate(limit=4).ffill().bfill()
    s.name = "price"
    s.to_frame().to_parquet(path)
    return s
