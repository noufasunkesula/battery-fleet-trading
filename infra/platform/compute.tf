data "aws_iot_endpoint" "data" {
  endpoint_type = "iot:Data-ATS"
}

# Engine Lambdas (one ARM64 image, one handler each), least-privilege role.

locals {
  functions = {
    ingest   = { memory = 512, timeout = 60 }
    plan     = { memory = 3008, timeout = 180 }
    dispatch = { memory = 512, timeout = 60 }
    halt     = { memory = 512, timeout = 60 }
    explain  = { memory = 512, timeout = 60 }
  }
}

data "aws_iam_policy_document" "lambda_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "engine" {
  name               = "${local.name}-engine"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

data "aws_iam_policy_document" "engine" {
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.fn["ingest"].arn}:*", "${aws_cloudwatch_log_group.fn["plan"].arn}:*", "${aws_cloudwatch_log_group.fn["dispatch"].arn}:*", "${aws_cloudwatch_log_group.fn["halt"].arn}:*", "${aws_cloudwatch_log_group.fn["explain"].arn}:*"]
  }
  statement {
    sid       = "State"
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem"]
    resources = [aws_dynamodb_table.state.arn]
  }
  statement {
    sid       = "Lake"
    actions   = ["s3:GetObject", "s3:PutObject"]
    resources = ["${aws_s3_bucket.data.arn}/market/*", "${aws_s3_bucket.data.arn}/audit/*"]
  }
  statement {
    sid       = "Kms"
    actions   = ["kms:Decrypt", "kms:GenerateDataKey"]
    resources = [aws_kms_key.vpp.arn]
  }
  statement {
    sid       = "Metrics"
    actions   = ["cloudwatch:PutMetricData"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "cloudwatch:namespace"
      values   = ["VPP"]
    }
  }
  statement {
    sid       = "Telemetry"
    actions   = ["iot:Publish"]
    resources = ["arn:aws:iot:${data.aws_region.current.region}:${local.acct}:topic/vpp/fleet/*"]
  }
  statement {
    sid       = "Tracing"
    actions   = ["xray:PutTraceSegments", "xray:PutTelemetryRecords"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "engine" {
  role   = aws_iam_role.engine.id
  policy = data.aws_iam_policy_document.engine.json
}

resource "aws_cloudwatch_log_group" "fn" {
  for_each          = local.functions
  name              = "/aws/lambda/${local.name}-${each.key}"
  retention_in_days = 3
  kms_key_id        = aws_kms_key.vpp.arn
}

resource "aws_lambda_function" "fn" {
  for_each      = local.functions
  function_name = "${local.name}-${each.key}"
  role          = aws_iam_role.engine.arn
  package_type  = "Image"
  image_uri     = var.image_uri
  architectures = ["arm64"]
  memory_size   = each.value.memory
  timeout       = each.value.timeout
  kms_key_arn   = aws_kms_key.vpp.arn

  image_config {
    command = ["services.handlers.${each.key}"]
  }

  environment {
    variables = {
      STATE_TABLE      = aws_dynamodb_table.state.name
      DATA_BUCKET      = aws_s3_bucket.data.bucket
      IOT_TOPIC_PREFIX = "vpp/fleet"
      GRID_CAP_MW      = tostring(var.grid_cap_mw)
      IOT_ENDPOINT     = "https://${data.aws_iot_endpoint.data.endpoint_address}"
      COPILOT_MODEL    = "apac.amazon.nova-lite-v1:0"
      GUARDRAIL_ID     = aws_bedrock_guardrail.copilot.guardrail_id
    }
  }

  tracing_config { mode = "Active" }
  depends_on = [aws_cloudwatch_log_group.fn, aws_iam_role_policy.engine]
}
