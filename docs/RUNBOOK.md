# Runbook

Prereqs: AWS CLI v2 (`aws login`, profile `p1`), Terraform ≥ 1.11, Python 3.13, a GitHub repo.

## 0 · Backtest locally (no AWS)
```bash
python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt pytest matplotlib
pytest -q tests
python -m vpp.backtest --start 2025-12-01 --end 2026-12-01 --train-days 120
python -m scripts.plot_results
```

## 1 · Bootstrap (state bucket, ECR, OIDC role)
```bash
terraform -chdir=infra/bootstrap init && terraform -chdir=infra/bootstrap apply
```
Set repo variables `AWS_CI_ROLE_ARN` and `ECR_REPOSITORY_URL` from the outputs. Push to `main` and CI
builds, scans and pushes `p2-vpp-engine:<sha>`.

## 2 · Platform
```bash
terraform -chdir=infra/platform init
terraform -chdir=infra/platform apply -var image_uri=<ecr_url>:<sha>
```

## 3 · Operate
```bash
aws stepfunctions start-execution --state-machine-arn <arn> --input '{"trigger":"manual"}'
aws lambda invoke --function-name p2-vpp-explain --payload '{"question":"Why is the fleet charging now?"}' \
  --cli-binary-format raw-in-base64-out out.json && cat out.json
```
The dashboard URL is a Terraform output. Kill switch: `terraform apply -var schedule_enabled=false`
(or a stale feed or any failing risk check triggers it automatically).

## 4 · Teardown
```bash
terraform -chdir=infra/platform destroy -var image_uri=x
terraform -chdir=infra/bootstrap destroy
bash scripts/verify-teardown.sh     # must print TEARDOWN VERIFIED
```
