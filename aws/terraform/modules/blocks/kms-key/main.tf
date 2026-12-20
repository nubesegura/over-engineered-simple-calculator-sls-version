data "aws_partition" "current" {}

data "aws_region" "current" {}

data "aws_caller_identity" "current" {}

locals {
  alias_name   = "alias/kms-${var.region_code}-${var.context}-${var.env_type}"
  account_root = "arn:${data.aws_partition.current.partition}:iam::${data.aws_caller_identity.current.account_id}:root"
  via_services = [for s in var.via_services : "${s}.${data.aws_region.current.region}.${data.aws_partition.current.dns_suffix}"]

  # Four statements, in this order: administration, usage through the services of the workload, grants only for
  # AWS resources, and the service producers of this account.
  key_policy = {
    Version = "2012-10-17"
    Id      = "MainKeyPolicy"
    Statement = [
      {
        Sid       = "KeyAdministration"
        Effect    = "Allow"
        Principal = { AWS = local.account_root }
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
        Sid       = "KeyUsageByAccountPrincipals"
        Effect    = "Allow"
        Principal = { AWS = local.account_root }
        Action = [
          "kms:Encrypt",
          "kms:Decrypt",
          "kms:ReEncrypt*",
          "kms:GenerateDataKey*",
          "kms:DescribeKey",
        ]
        Resource  = "*"
        Condition = { StringEquals = { "kms:ViaService" = local.via_services } }
      },
      {
        Sid       = "KeyGrantsForAwsResources"
        Effect    = "Allow"
        Principal = { AWS = local.account_root }
        Action    = "kms:CreateGrant"
        Resource  = "*"
        Condition = {
          StringEquals = { "kms:ViaService" = local.via_services }
          Bool         = { "kms:GrantIsForAWSResource" = "true" }
        }
      },
      {
        Sid       = "AwsServiceProducers"
        Effect    = "Allow"
        Principal = { Service = var.service_producers }
        Action    = ["kms:Decrypt", "kms:GenerateDataKey*"]
        Resource  = "*"
        Condition = { StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id } }
      },
    ]
  }
}

# No tags argument: the five mandatory tags come from the provider default_tags and no extra tag is added.
resource "aws_kms_key" "this" {
  description             = var.description
  enable_key_rotation     = true
  deletion_window_in_days = var.deletion_window_days
  policy                  = jsonencode(local.key_policy)
}

resource "aws_kms_alias" "this" {
  name          = local.alias_name
  target_key_id = aws_kms_key.this.key_id
}
