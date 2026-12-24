# Trading loop: EventBridge Scheduler -> Step Functions (ingest -> plan -> risk gate -> dispatch | halt).

resource "aws_cloudwatch_log_group" "sfn" {
  name              = "/aws/vendedlogs/states/${local.name}-trading-loop"
  retention_in_days = 3
  kms_key_id        = aws_kms_key.vpp.arn
}

data "aws_iam_policy_document" "sfn_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["states.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "sfn" {
  name               = "${local.name}-sfn"
  assume_role_policy = data.aws_iam_policy_document.sfn_trust.json
}

resource "aws_iam_role_policy" "sfn" {
  role = aws_iam_role.sfn.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "lambda:InvokeFunction", Resource = [for k, f in aws_lambda_function.fn : f.arn if k != "explain"] },
      { Effect = "Allow", Action = ["logs:CreateLogDelivery", "logs:GetLogDelivery", "logs:UpdateLogDelivery", "logs:DeleteLogDelivery",
      "logs:ListLogDeliveries", "logs:PutResourcePolicy", "logs:DescribeResourcePolicies", "logs:DescribeLogGroups"], Resource = "*" },
      { Effect = "Allow", Action = ["xray:PutTraceSegments", "xray:PutTelemetryRecords", "xray:GetSamplingRules", "xray:GetSamplingTargets"], Resource = "*" },
      { Effect = "Allow", Action = ["kms:GenerateDataKey", "kms:Decrypt"], Resource = aws_kms_key.vpp.arn },
    ]
  })
}

resource "aws_sfn_state_machine" "loop" {
  name     = "${local.name}-trading-loop"
  role_arn = aws_iam_role.sfn.arn
  type     = "STANDARD"

  definition = jsonencode({
    Comment       = "One settlement period of the battery fleet trading loop"
    QueryLanguage = "JSONata"
    StartAt       = "Ingest"
    States = {
      Ingest = {
        Type      = "Task", Resource = "arn:aws:states:::lambda:invoke"
        Arguments = { FunctionName = aws_lambda_function.fn["ingest"].arn, Payload = "{% $states.input %}" }
        Output    = "{% $states.result.Payload %}"
        Retry     = [{ ErrorEquals = ["States.ALL"], IntervalSeconds = 5, MaxAttempts = 3, BackoffRate = 2 }]
        Next      = "Plan"
      }
      Plan = {
        Type      = "Task", Resource = "arn:aws:states:::lambda:invoke"
        Arguments = { FunctionName = aws_lambda_function.fn["plan"].arn, Payload = "{% $states.input %}" }
        Output    = "{% $states.result.Payload %}"
        Retry     = [{ ErrorEquals = ["Lambda.ServiceException", "Lambda.TooManyRequestsException"], MaxAttempts = 2 }]
        Catch     = [{ ErrorEquals = ["States.ALL"], Next = "Halt", Output = "{% {'period': $now(), 'error': $states.errorOutput} %}" }]
        Next      = "RiskGate"
      }
      RiskGate = {
        Type    = "Choice"
        Choices = [{ Condition = "{% $states.input.approved = true %}", Next = "Dispatch" }]
        Default = "Halt"
      }
      Dispatch = {
        Type      = "Task", Resource = "arn:aws:states:::lambda:invoke"
        Arguments = { FunctionName = aws_lambda_function.fn["dispatch"].arn, Payload = "{% $states.input %}" }
        Output    = "{% $states.result.Payload %}"
        End       = true
      }
      Halt = {
        Type      = "Task", Resource = "arn:aws:states:::lambda:invoke"
        Arguments = { FunctionName = aws_lambda_function.fn["halt"].arn, Payload = "{% $states.input %}" }
        Output    = "{% $states.result.Payload %}"
        End       = true
      }
    }
  })

  logging_configuration {
    log_destination        = "${aws_cloudwatch_log_group.sfn.arn}:*"
    include_execution_data = true
    level                  = "ALL"
  }
  tracing_configuration { enabled = true }
  encryption_configuration {
    type                              = "CUSTOMER_MANAGED_KMS_KEY"
    kms_key_id                        = aws_kms_key.vpp.arn
    kms_data_key_reuse_period_seconds = 300
  }
}

data "aws_iam_policy_document" "scheduler_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["scheduler.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "scheduler" {
  name               = "${local.name}-scheduler"
  assume_role_policy = data.aws_iam_policy_document.scheduler_trust.json
}

resource "aws_iam_role_policy" "scheduler" {
  role = aws_iam_role.scheduler.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = "states:StartExecution", Resource = aws_sfn_state_machine.loop.arn }
  ] })
}

resource "aws_scheduler_schedule" "every_period" {
  name                = "${local.name}-every-settlement-period"
  schedule_expression = "cron(2,32 * * * ? *)" # 2 min after each half-hour, once the MID print lands
  state               = var.schedule_enabled ? "ENABLED" : "DISABLED"
  flexible_time_window { mode = "OFF" }
  target {
    arn      = aws_sfn_state_machine.loop.arn
    role_arn = aws_iam_role.scheduler.arn
    input    = jsonencode({ trigger = "schedule" })
    retry_policy { maximum_retry_attempts = 1 }
  }
}
