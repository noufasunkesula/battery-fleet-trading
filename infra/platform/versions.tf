terraform {
  required_version = ">= 1.11"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }
  backend "s3" {
    bucket       = "p2-vpp-tfstate-986724427840"
    key          = "platform/terraform.tfstate"
    region       = "ap-south-1"
    profile      = "p1"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region              = var.region
  profile             = "p1"
  allowed_account_ids = [var.expected_account_id]
  default_tags {
    tags = { project = "p2-battery-fleet", owner = "noufa", ttl = "ephemeral" }
  }
}

variable "region" {
  type    = string
  default = "ap-south-1"
}

variable "expected_account_id" {
  type    = string
  default = "986724427840"
}

variable "image_uri" {
  description = "Engine image (immutable tag) pushed by CI"
  type        = string
}

variable "grid_cap_mw" {
  type    = number
  default = 250
}

variable "schedule_enabled" {
  description = "Run the trading loop every settlement period"
  type        = bool
  default     = true
}

data "aws_caller_identity" "me" {}
data "aws_region" "current" {}

locals {
  name = "p2-vpp"
  acct = data.aws_caller_identity.me.account_id
}
