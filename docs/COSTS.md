# Cost model (ap-south-1, a few hours of live running)

| Component | Driver | Estimate |
|---|---|---|
| Lambda (arm64) | ~48 loop runs/day × (ingest 512 MB ~5 s + plan 3 GB ~40 s) | < $0.10 |
| Step Functions Standard | 5 transitions per run | < $0.01 |
| EventBridge Scheduler | 48 invocations/day | free tier |
| DynamoDB on-demand | a few hundred reads/writes | < $0.01 |
| S3 + KMS | MBs of Parquet/ledger, 1 CMK prorated | ~$0.05 |
| IoT Core | 12 messages per run | < $0.01 |
| Bedrock Nova Lite | ~1k tokens per copilot question | < $0.05 |
| CloudWatch | dashboard + 3 alarms + logs (3-day retention) | ~$0.10 |
| ECR | ~300 MB image | < $0.05 |
| **Total for a demo session** | | **≈ $0.50** |

No NAT gateways, load balancers, or always-on compute. An idle platform costs ~$0.
