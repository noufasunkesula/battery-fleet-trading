"""Lambda entry points for the trading pipeline (one image, one handler per function).

Step Functions runs: ingest -> plan -> (risk-approved?) -> dispatch, every settlement period (30 min).
State lives in DynamoDB; every decision is appended to a hash-chained audit ledger in S3.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import boto3
import numpy as np
import pandas as pd

from vpp.assets import default_fleet
from vpp.data import API, PROVIDER
from vpp.forecast import SPD, QuantileForecaster, spread_calibrate
from vpp.optimize import DT, optimise_fleet
from vpp.risk import RiskLimits, check

TABLE = os.environ.get("STATE_TABLE", "p2-vpp-state")
BUCKET = os.environ.get("DATA_BUCKET", "")
IOT_TOPIC = os.environ.get("IOT_TOPIC_PREFIX", "vpp/fleet")
GRID_CAP = float(os.environ.get("GRID_CAP_MW", "250"))

_ddb = boto3.resource("dynamodb").Table(TABLE)
_s3 = boto3.client("s3")
_cw = boto3.client("cloudwatch")
FLEET = default_fleet()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _put_state(pk: str, sk: str, body: dict) -> None:
    _ddb.put_item(Item={"pk": pk, "sk": sk, **json.loads(json.dumps(body), parse_float=Decimal)})


def _get_state(pk: str, sk: str) -> dict | None:
    item = _ddb.get_item(Key={"pk": pk, "sk": sk}).get("Item")
    return json.loads(json.dumps(item, default=float)) if item else None


def _metric(name: str, value: float, unit: str = "None", **dims) -> None:
    _cw.put_metric_data(Namespace="VPP", MetricData=[{
        "MetricName": name, "Value": float(value), "Unit": unit,
        "Dimensions": [{"Name": k, "Value": str(v)} for k, v in dims.items()]}])


# ---------------------------------------------------------------- ingest
def ingest(event, _ctx):
    """Pull the last 15 days of GB market index prices; persist to S3 as Parquet."""
    import requests
    end = _now()
    start = end - timedelta(days=15)
    frames = []
    cur = start
    while cur < end:
        nxt = min(cur + timedelta(days=7), end)
        r = requests.get(API, params={"from": cur.strftime("%Y-%m-%dT%H:%MZ"), "to": nxt.strftime("%Y-%m-%dT%H:%MZ"),
                                      "dataProviders": PROVIDER, "format": "json"}, timeout=30)
        r.raise_for_status()
        frames.append(pd.DataFrame(r.json()["data"]))
        cur = nxt
    df = pd.concat(frames)
    df["startTime"] = pd.to_datetime(df["startTime"], utc=True)
    s = df.drop_duplicates("startTime").set_index("startTime")["price"].astype(float).sort_index()
    last = s.index.max()
    key = f"market/gb_mid/dt={end:%Y-%m-%d}/{end:%H%M}.parquet"
    s.to_frame().to_parquet("/tmp/p.parquet")
    _s3.upload_file("/tmp/p.parquet", BUCKET, key)
    age = (end - last.to_pydatetime()).total_seconds() / 60
    _put_state("market", "latest", {"key": key, "last_period": last.isoformat(), "age_min": age,
                                    "last_price": float(s.iloc[-1])})
    _metric("MarketDataAgeMinutes", age, "None")
    return {"key": key, "last_period": last.isoformat(), "age_min": age}


# ---------------------------------------------------------------- plan
def plan(event, _ctx):
    """Forecast the next 24 h, optimise the fleet (rolling horizon), run the pre-trade risk engine."""
    key = event["key"]
    _s3.download_file(BUCKET, key, "/tmp/p.parquet")
    hist = pd.read_parquet("/tmp/p.parquet")["price"]
    hist = hist.reindex(pd.date_range(hist.index.min(), hist.index.max(), freq="30min")).interpolate().ffill()
    nxt = hist.index.max() + pd.Timedelta(minutes=30)
    day = nxt.floor("D")
    model = QuantileForecaster(max_iter=150).fit(hist)
    fc = pd.concat([model.predict_day(hist, day), model.predict_day(hist, day + pd.Timedelta(days=1))])
    fc = fc[fc.index >= nxt].iloc[:SPD]                     # rolling 24 h horizon from the next period

    fleet_state = _get_state("fleet", "soc") or {}
    soc0 = np.array([fleet_state.get(b.name, 0.5 * b.energy_mwh) for b in FLEET])
    plan_prices = spread_calibrate(fc["p50"].to_numpy(), hist.to_numpy())
    sched = optimise_fleet(plan_prices, FLEET, soc0=soc0, grid_cap_mw=GRID_CAP, time_limit=20)
    decision = check(sched, FLEET, fc["p10"].to_numpy(), fc["p50"].to_numpy(), fc["p90"].to_numpy(),
                     data_age_min=float(event.get("age_min", 0)), limits=RiskLimits(grid_cap_mw=GRID_CAP))

    first = {b.name: {"charge_mw": round(float(sched.charge[i, 0]), 3),
                      "discharge_mw": round(float(sched.discharge[i, 0]), 3)} for i, b in enumerate(FLEET)}
    record = {
        "period": nxt.isoformat(), "approved": decision.approved, "checks": decision.checks,
        "reasons": decision.reasons, "schedule_hash": decision.schedule_hash,
        "expected_value_gbp": round(sched.objective, 2), "net_mw_next": round(float(sched.net[0]), 3),
        "forecast_p50_next": round(float(fc["p50"].iloc[0]), 2), "orders": first,
        "horizon": {"p10": fc["p10"].round(2).tolist(), "p50": fc["p50"].round(2).tolist(),
                    "p90": fc["p90"].round(2).tolist(), "net_mw": np.round(sched.net, 3).tolist()},
    }
    _append_audit(record)
    _put_state("plan", "latest", record)
    _metric("ExpectedValueGBP", sched.objective)
    _metric("RiskApproved", 1 if decision.approved else 0)
    return {"approved": decision.approved, "period": record["period"], "orders": first,
            "reasons": decision.reasons}


def _append_audit(record: dict) -> None:
    """Tamper-evident ledger: each entry commits to the previous entry's hash."""
    head = _get_state("audit", "head") or {"hash": "genesis", "seq": 0}
    seq = int(head["seq"]) + 1
    body = json.dumps({"seq": seq, "prev": head["hash"], **record}, sort_keys=True)
    h = hashlib.sha256(body.encode()).hexdigest()
    _s3.put_object(Bucket=BUCKET, Key=f"audit/{seq:08d}-{h[:12]}.json", Body=body,
                   ContentType="application/json", ServerSideEncryption="aws:kms")
    _put_state("audit", "head", {"hash": h, "seq": seq})


# ---------------------------------------------------------------- dispatch (digital twin)
def dispatch(event, _ctx):
    """Apply approved setpoints to the battery digital twins and publish telemetry over MQTT."""
    iot = boto3.client("iot-data", endpoint_url=os.environ.get("IOT_ENDPOINT"))
    fleet_state = _get_state("fleet", "soc") or {}
    out = {}
    for b in FLEET:
        o = event["orders"][b.name]
        soc = float(fleet_state.get(b.name, 0.5 * b.energy_mwh))
        soc += (b.eta_c * o["charge_mw"] - o["discharge_mw"] / b.eta_d) * DT
        soc = min(max(soc, b.soc_min * b.energy_mwh), b.soc_max * b.energy_mwh)
        out[b.name] = round(soc, 4)
        iot.publish(topic=f"{IOT_TOPIC}/{b.name}/telemetry", qos=1, payload=json.dumps({
            "asset": b.name, "ts": _now().isoformat(), "period": event["period"],
            "soc_mwh": round(soc, 3), "soc_pct": round(100 * soc / b.energy_mwh, 1),
            "setpoint_mw": round(o["discharge_mw"] - o["charge_mw"], 3), "lat": b.lat, "lon": b.lon}))
    _put_state("fleet", "soc", out)
    _metric("FleetSoCMWh", sum(out.values()))
    _metric("FleetNetMW", sum(event["orders"][b.name]["discharge_mw"] - event["orders"][b.name]["charge_mw"]
                              for b in FLEET))
    return {"dispatched": len(out)}


# ---------------------------------------------------------------- halt
def halt(event, _ctx):
    """Risk rejected the plan: hold all assets at zero setpoint and raise a metric/alarm."""
    _metric("RiskRejections", 1)
    return dispatch({"period": event["period"],
                     "orders": {b.name: {"charge_mw": 0.0, "discharge_mw": 0.0} for b in FLEET}}, None)


# ---------------------------------------------------------------- copilot
COPILOT_MODEL = os.environ.get("COPILOT_MODEL", "apac.amazon.nova-lite-v1:0")
GUARDRAIL_ID = os.environ.get("GUARDRAIL_ID", "")
GUARDRAIL_VERSION = os.environ.get("GUARDRAIL_VERSION", "DRAFT")

SYSTEM = (
    "You are the trading-desk copilot for a grid battery fleet. Answer ONLY from the JSON decision record "
    "provided: forecast quantiles (GBP/MWh), planned fleet net position (MW, + = export), risk checks and "
    "per-asset orders. Explain the economics (charge when cheap, discharge into peaks, wear cost, round-trip "
    "losses) and any risk-gate outcome. Quote numbers from the record. If the record does not contain the "
    "answer, say so. Never recommend overriding a risk check. Keep answers under 150 words."
)


def explain(event, _ctx):
    """Grounded Q&A over the latest audited plan: 'why is the fleet exporting at 18:00?'"""
    question = str(event.get("question", "Summarise the current plan and why."))[:500]
    record = _get_state("plan", "latest")
    if not record:
        return {"answer": "No plan has been produced yet."}
    h = record.get("horizon", {})
    periods = pd.date_range(record["period"], periods=len(h.get("p50", [])), freq="30min")
    table = [{"t": t.strftime("%H:%M"), "p10": a, "p50": b, "p90": c, "net_mw": n}
             for t, a, b, c, n in zip(periods, h.get("p10", []), h.get("p50", []), h.get("p90", []),
                                      h.get("net_mw", []), strict=False)]
    context = {k: record[k] for k in ("period", "approved", "checks", "reasons", "expected_value_gbp",
                                      "schedule_hash") if k in record}
    context["horizon"] = table
    kwargs = {}
    if GUARDRAIL_ID:
        kwargs["guardrailConfig"] = {"guardrailIdentifier": GUARDRAIL_ID, "guardrailVersion": GUARDRAIL_VERSION}
    resp = boto3.client("bedrock-runtime").converse(
        modelId=COPILOT_MODEL,
        system=[{"text": SYSTEM}],
        messages=[{"role": "user", "content": [{"text": f"Decision record:\n{json.dumps(context)}\n\nQuestion: {question}"}]}],
        inferenceConfig={"maxTokens": 400, "temperature": 0.1},
        **kwargs,
    )
    answer = resp["output"]["message"]["content"][0]["text"]
    _metric("CopilotTokens", resp["usage"]["totalTokens"])
    return {"answer": answer, "grounded_on": record["schedule_hash"], "period": record["period"],
            "stop_reason": resp.get("stopReason")}
