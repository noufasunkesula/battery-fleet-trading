# Architecture decisions

## ADR-001 · GB wholesale market, Elexon BMRS Market Index Data
GB has Europe's most active merchant battery market and Elexon publishes half-hourly prices with no API key,
so anyone can reproduce the backtest. The ingester caches to Parquet so offline runs are deterministic.

## ADR-002 · MILP (HiGHS) over heuristics or RL
Battery arbitrage with SoC dynamics, efficiency losses, no simultaneous charge/discharge and a shared grid
connection is a textbook mixed-integer program. HiGHS (via SciPy) solves the 12-asset × 48-period fleet in
~0.2 s, is open source, and produces provably optimal, auditable schedules. RL would be slower to train,
harder to explain to a risk committee, and gives no optimality guarantee.

## ADR-003 · Degradation priced inside the objective
Each MWh discharged carries a wear cost derived from a Wöhler cycle-life curve (replacement value ÷
lifetime throughput). The optimiser only trades spreads that beat round-trip losses plus wear, which is
what protects asset value. A separate daily cycle budget bounds warranty exposure.

## ADR-004 · Quantile gradient boosting for probabilistic forecasts
P10/P50/P90 from histogram gradient boosting with leak-free lag and calendar features. It trains in seconds
on CPU, so no GPU is needed, and gives the risk gate a calibrated uncertainty band. The no-look-ahead
property is enforced by a unit test.

## ADR-005 · Deterministic pre-trade risk gate, fail-safe to 0 MW
Seven explainable checks (solver status, data freshness, price bands, forecast spread, grid cap, SoC
envelope, cycle budget). Any failure routes Step Functions to `Halt`, which holds the fleet at 0 MW and
raises an alarm. The ML model can propose; only deterministic code can approve.

## ADR-006 · Hash-chained decision ledger
Every plan (approved or not) is written to S3 with the SHA-256 of the previous entry, so tampering with
history breaks the chain. The ledger head lives in DynamoDB.

## ADR-007 · Serverless, one container image
Lambda (arm64/Graviton) + Step Functions + EventBridge Scheduler + DynamoDB on-demand + S3. The platform
costs nothing when idle. A single image with per-function `image_config.command` keeps the dependency
set identical across functions.

## ADR-008 · Grounded copilot (Amazon Nova Lite) behind Bedrock Guardrails
Traders ask "why are we exporting at 18:00?". The copilot only sees the audited decision record, runs at
temperature 0.1 and is guarded against prompt attacks, investment advice and requests to override risk.
Nova Lite through the APAC inference profile is the lowest-cost capable model in-region.

## ADR-009 · Keyless CI with GitHub OIDC
CI assumes an IAM role restricted to `repo:<owner>/<repo>:ref:refs/heads/main` with ECR-push-only
permissions. No access keys exist anywhere. Images are tagged with the commit SHA in an immutable repo.

## ADR-010 · Everything ephemeral
`force_destroy` buckets, `force_delete` ECR, a 7-day KMS deletion window and `scripts/verify-teardown.sh`,
which checks 13 resource classes, make teardown complete and provable.
