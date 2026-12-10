data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

locals {
  # Team naming convention: <acronym>-<region>-<context>[-<descriptor>]-<env-type>
  name_mid = "${replace(data.aws_region.current.region, "-", "")}-${var.context}"

  account_id   = data.aws_caller_identity.current.account_id
  account_root = "arn:aws:iam::${local.account_id}:root"
}

# ---------------------------------------------------------
# KMS key (one customer managed key per environment)
# ---------------------------------------------------------
resource "aws_kms_key" "main" {
  description             = "Main CMK of ${var.context} (${var.env_type})"
  enable_key_rotation     = true
  deletion_window_in_days = var.deletion_window_in_days

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        # Any principal of the account with IAM permissions can administer the key.
        Sid       = "KeyAdministration"
        Effect    = "Allow"
        Principal = { AWS = local.account_root }
        # The team's administration statement (KMS-06), plus on-demand rotation.
        Action = [
          "kms:Describe*",
          "kms:PutKeyPolicy",
          "kms:Create*",
          "kms:Update*",
          "kms:Enable*",
          "kms:RevokeGrant",
          "kms:List*",
          "kms:Disable*",
          "kms:Get*",
          "kms:Delete*",
          "kms:ScheduleKeyDeletion",
          "kms:CancelKeyDeletion",
          "kms:TagResource",
          "kms:UntagResource",
          "kms:RetireGrant",
          "kms:RotateKeyOnDemand",
        ]
        Resource = "*"
      },
      {
        # Data plane for the workload roles (Lambda, backup...). Each role still needs its
        # own IAM permission on this key: the key policy only delegates to IAM.
        Sid       = "KeyUsageByAccountPrincipals"
        Effect    = "Allow"
        Principal = { AWS = local.account_root }
        Action = [
          "kms:Encrypt",
          "kms:Decrypt",
          "kms:ReEncrypt*",
          "kms:GenerateDataKey*",
          "kms:DescribeKey",
          "kms:CreateGrant",
        ]
        Resource = "*"
      },
      {
        # Log groups of this account only (Lambda, API Gateway access logs, WAF).
        Sid       = "CloudWatchLogs"
        Effect    = "Allow"
        Principal = { Service = "logs.${data.aws_region.current.region}.amazonaws.com" }
        Action = [
          "kms:Encrypt*",
          "kms:Decrypt*",
          "kms:ReEncrypt*",
          "kms:GenerateDataKey*",
          "kms:Describe*",
        ]
        Resource = "*"
        Condition = {
          ArnLike = {
            "kms:EncryptionContext:aws:logs:arn" = "arn:aws:logs:${data.aws_region.current.region}:${local.account_id}:log-group:*"
          }
        }
      },
      {
        # Service producers that write to encrypted queues/topics: EventBridge rules
        # (history queue, alert DLQ, SNS topic) and CloudWatch alarms (SNS topic).
        # Without this, alerts and history events are silently dropped.
        Sid    = "AwsServiceProducers"
        Effect = "Allow"
        Principal = {
          Service = ["events.amazonaws.com", "cloudwatch.amazonaws.com"]
        }
        Action   = ["kms:Decrypt", "kms:GenerateDataKey*"]
        Resource = "*"
        Condition = {
          StringEquals = { "aws:SourceAccount" = local.account_id }
        }
      },
    ]
  })

  # KMS keys have no name attribute: the convention goes in the Name tag.
  tags = {
    Name = "kms-${local.name_mid}-${var.env_type}"
  }
}

resource "aws_kms_alias" "main" {
  name          = "alias/kms-${local.name_mid}-${var.env_type}"
  target_key_id = aws_kms_key.main.key_id
}
