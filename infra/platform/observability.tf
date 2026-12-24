# Telemetry ingestion (IoT Core rule), dashboard and alarms.

resource "aws_cloudwatch_log_group" "telemetry" {
  name              = "/vpp/fleet-telemetry"
  retention_in_days = 3
  kms_key_id        = aws_kms_key.vpp.arn
}

data "aws_iam_policy_document" "iot_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["iot.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "iot_rule" {
  name               = "${local.name}-iot-rule"
  assume_role_policy = data.aws_iam_policy_document.iot_trust.json
}

resource "aws_iam_role_policy" "iot_rule" {
  role = aws_iam_role.iot_rule.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = "dynamodb:PutItem", Resource = aws_dynamodb_table.state.arn },
    { Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"], Resource = "${aws_cloudwatch_log_group.telemetry.arn}:*" },
    { Effect = "Allow", Action = ["kms:GenerateDataKey", "kms:Decrypt"], Resource = aws_kms_key.vpp.arn },
  ] })
}

resource "aws_iot_topic_rule" "telemetry" {
  name        = "p2_vpp_fleet_telemetry"
  enabled     = true
  sql         = "SELECT *, concat('telemetry#', asset) AS pk, 'latest' AS sk FROM 'vpp/fleet/+/telemetry'"
  sql_version = "2016-03-23"

  dynamodbv2 {
    role_arn = aws_iam_role.iot_rule.arn
    put_item { table_name = aws_dynamodb_table.state.name }
  }
  cloudwatch_logs {
    log_group_name = aws_cloudwatch_log_group.telemetry.name
    role_arn       = aws_iam_role.iot_rule.arn
  }
}

resource "aws_cloudwatch_metric_alarm" "stale_market_data" {
  alarm_name          = "${local.name}-stale-market-data"
  alarm_description   = "Market feed older than 2 h: the risk engine will block trading"
  namespace           = "VPP"
  metric_name         = "MarketDataAgeMinutes"
  statistic           = "Maximum"
  period              = 1800
  evaluation_periods  = 1
  threshold           = 120
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "breaching"
}

resource "aws_cloudwatch_metric_alarm" "risk_rejections" {
  alarm_name          = "${local.name}-risk-rejections"
  alarm_description   = "Pre-trade risk engine rejected a plan; fleet held at 0 MW"
  namespace           = "VPP"
  metric_name         = "RiskRejections"
  statistic           = "Sum"
  period              = 1800
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
}

resource "aws_cloudwatch_metric_alarm" "loop_failures" {
  alarm_name          = "${local.name}-trading-loop-failed"
  namespace           = "AWS/States"
  metric_name         = "ExecutionsFailed"
  dimensions          = { StateMachineArn = aws_sfn_state_machine.loop.arn }
  statistic           = "Sum"
  period              = 1800
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
}

resource "aws_cloudwatch_dashboard" "vpp" {
  dashboard_name = "${local.name}-trading-desk"
  dashboard_body = jsonencode({
    widgets = [
      { type = "metric", x = 0, y = 0, width = 8, height = 6, properties = {
        title = "Expected value of plan (GBP)", region = data.aws_region.current.region, stat = "Average", period = 1800,
      metrics = [["VPP", "ExpectedValueGBP"]] } },
      { type = "metric", x = 8, y = 0, width = 8, height = 6, properties = {
        title = "Fleet net position (MW, + = export)", region = data.aws_region.current.region, stat = "Average", period = 1800,
      metrics = [["VPP", "FleetNetMW"]] } },
      { type = "metric", x = 16, y = 0, width = 8, height = 6, properties = {
        title = "Fleet stored energy (MWh)", region = data.aws_region.current.region, stat = "Average", period = 1800,
      metrics = [["VPP", "FleetSoCMWh"]] } },
      { type = "metric", x = 0, y = 6, width = 8, height = 6, properties = {
        title = "Market data age (min)", region = data.aws_region.current.region, stat = "Maximum", period = 1800,
      metrics = [["VPP", "MarketDataAgeMinutes"]] } },
      { type = "metric", x = 8, y = 6, width = 8, height = 6, properties = {
        title = "Risk gate (1 = approved)", region = data.aws_region.current.region, stat = "Minimum", period = 1800,
      metrics = [["VPP", "RiskApproved"]] } },
      { type = "metric", x = 16, y = 6, width = 8, height = 6, properties = {
        title = "Trading loop executions", region = data.aws_region.current.region, stat = "Sum", period = 1800,
        metrics = [["AWS/States", "ExecutionsSucceeded", "StateMachineArn", aws_sfn_state_machine.loop.arn],
      ["AWS/States", "ExecutionsFailed", "StateMachineArn", aws_sfn_state_machine.loop.arn]] } },
    ]
  })
}

output "state_machine_arn" { value = aws_sfn_state_machine.loop.arn }
output "data_bucket" { value = aws_s3_bucket.data.bucket }
output "dashboard_url" {
  value = "https://${data.aws_region.current.region}.console.aws.amazon.com/cloudwatch/home#dashboards/dashboard/${aws_cloudwatch_dashboard.vpp.dashboard_name}"
}
