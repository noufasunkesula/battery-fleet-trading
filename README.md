# AI Battery Fleet Trading Platform

An end-to-end trading and optimisation platform for a fleet of grid-scale batteries (a virtual power plant).
It forecasts GB wholesale power prices probabilistically, co-optimises trading revenue against battery wear
with a fleet-wide MILP, passes every plan through a deterministic pre-trade risk gate, dispatches setpoints
to battery digital twins over MQTT, and lets traders interrogate each decision through a grounded LLM copilot.
It runs fully serverless on AWS.

[![25-second walkthrough](media/battery-fleet-trading-poster.jpg)](media/battery-fleet-trading.mp4)

▶ **[Watch the 25-second teaser](media/battery-fleet-trading.mp4)** · **[Watch the 3-minute architecture walkthrough](media/battery-fleet-architecture-walkthrough.mp4)** (narrated, [captions](media/battery-fleet-architecture-walkthrough.srt))

![Architecture](diagrams/png/01-vpp-architecture.png)

## Results on real GB market data

Walk-forward backtest, 245 days (2026-03-31 .. 2026-11-30), a 290 MW / 500 MWh fleet, real Elexon prices, no look-ahead.

| Strategy | £/MW/yr | Capture vs. perfect | Cycles/day | Fleet SoH at end |
|---|---|---|---|---|
| Perfect foresight (ceiling) | £44,285 | 100% | 1.05 | 98.10% |
| **Calibrated quantile forecast + MILP** | £29,639 | 67% | 1.26 | 97.96% |
| Raw P50 forecast + MILP | £23,739 | 54% | 0.79 | 98.30% |
| Persistence (yesterday) + MILP | £24,076 | 54% | 1.06 | 98.09% |

- The production strategy earns **+23% more than the persistence baseline** and captures **67%** of the perfect-foresight ceiling.
- Forecast MAE **£26.72/MWh** vs. £30.32 for persistence (12% skill).
- **A lesson from the data:** a better forecast is not automatically a better trade. The raw P50 had lower error but *lower* P&L, because quantile regression shrinks the intraday spread and the optimiser stops seeing arbitrage. Rescaling the forecast's shape to realised volatility fixed it.
- Conformal recalibration lifts P10–P90 coverage from 49% to **79%** (target 80%), so the risk gate's uncertainty band is honest.
- **Known limitation:** day-ahead forecasts miss scarcity spikes (e.g. a £560/MWh evening). Intraday re-optimisation and balancing-market signals are the next step.
- P&L is wholesale arbitrage before wear cost; degradation is priced inside the optimiser and tracked as state of health.

**Live on AWS:** every execution runs Ingest → Plan → RiskGate → Dispatch in ~20 s.

![Live execution](media/live-step-functions-execution.jpg)

![Cumulative P&L](media/results-cumulative-pnl.png)
![Sample day](media/results-sample-day.png)

## What's inside

| Layer | What it does | Where |
|---|---|---|
| Market data | Elexon BMRS half-hourly market index, cached as Parquet | `vpp/data.py` |
| Assets | 12 GB sites (290 MW / 500 MWh), efficiency, SoC limits, Wöhler cycle-life wear cost, state-of-health tracking | `vpp/assets.py` |
| Forecast | Quantile gradient boosting (P10/P50/P90), leak-free features, walk-forward | `vpp/forecast.py` |
| Optimiser | Fleet MILP on HiGHS: SoC dynamics, no simultaneous charge/discharge, wear cost, cycle budget, shared grid cap | `vpp/optimize.py` |
| Risk gate | 7 deterministic checks (fresh data, price bands, forecast spread, grid, SoC, cycles, solver); fail-safe to 0 MW | `vpp/risk.py` |
| Backtest | Persistence vs. forecast vs. perfect foresight, £/MW/yr, capture rate, cycles, SoH | `vpp/backtest.py` |
| Runtime | EventBridge Scheduler → Step Functions → Lambda (arm64 image) every settlement period | `services/`, `infra/platform/` |
| Audit | SHA-256 hash-chained decision ledger in S3 (KMS), head in DynamoDB | `services/handlers.py` |
| Telemetry | Digital twins publish over AWS IoT Core; a topic rule lands it in DynamoDB + logs | `infra/platform/observability.tf` |
| Copilot | Amazon Nova Lite via Bedrock Converse, grounded only on the audited plan, behind Bedrock Guardrails | `services/handlers.py`, `infra/platform/copilot.tf` |
| Delivery | GitHub Actions: ruff, pytest, terraform validate/tflint, Checkov, Trivy (config + image), gitleaks; OIDC push to ECR | `.github/workflows/ci.yaml` |

![Decision loop](diagrams/png/02-vpp-decision-loop.png)
![Delivery](diagrams/png/03-vpp-delivery.png)

## Run it

```bash
pip install -r requirements.txt pytest matplotlib
pytest -q tests                                   # physics, no look-ahead, risk kill switches
python -m vpp.backtest --start 2025-12-01 --end 2026-12-01 --train-days 120
python -m scripts.plot_results
```

Deploying to AWS is covered in [docs/RUNBOOK.md](docs/RUNBOOK.md); a demo session costs about $0.50 ([docs/COSTS.md](docs/COSTS.md)).
Design rationale is in [docs/DECISIONS.md](docs/DECISIONS.md).

## Design principles

- **The model proposes; deterministic code approves.** ML never sends an order on its own.
- **Price the wear.** Every MWh carries its degradation cost, so the fleet only trades spreads that pay for themselves.
- **Fail safe.** Stale data, a wild forecast or a solver failure holds the fleet at 0 MW and raises an alarm.
- **Everything is auditable.** Hash-chained ledger, X-Ray traces, a copilot that can only quote the record.
- **No long-lived credentials.** CLI uses short-lived SSO-style sessions; CI uses OIDC.
