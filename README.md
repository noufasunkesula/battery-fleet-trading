# AI Battery Fleet Trading Platform

An end-to-end trading and optimisation platform for a fleet of grid-scale batteries (a virtual power plant).
It forecasts GB wholesale power prices probabilistically, co-optimises trading revenue against battery wear
with a fleet-wide MILP, passes every plan through a deterministic pre-trade risk gate, dispatches setpoints
to battery digital twins over MQTT, and lets traders interrogate each decision through a grounded LLM copilot.
It runs fully serverless on AWS.

![Architecture](diagrams/png/01-vpp-architecture.png)

## Results on real GB market data

<!-- RESULTS -->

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
