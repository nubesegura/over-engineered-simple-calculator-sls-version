# ---------------------------------------------------------
# AWS Backup (DDB-10): daily recovery points in a vault encrypted with the CMK.
# Complements PITR: recovery points survive the deletion of the table.
# ---------------------------------------------------------
resource "aws_backup_vault" "this" {
  count = var.backup_enabled ? 1 : 0

  name        = "bkv-${local.name_mid}-${var.descriptor}-${var.env_type}"
  kms_key_arn = var.kms_key_arn
}

resource "aws_backup_plan" "this" {
  count = var.backup_enabled ? 1 : 0

  name = "bkp-${local.name_mid}-${var.descriptor}-${var.env_type}"

  rule {
    rule_name         = "daily"
    target_vault_name = aws_backup_vault.this[0].name
    schedule          = "cron(0 5 * * ? *)" # 05:00 UTC

    lifecycle {
      delete_after = var.backup_retention_days
    }
  }
}

resource "aws_iam_role" "backup" {
  count = var.backup_enabled ? 1 : 0

  name = "role-${local.name_mid}-${var.descriptor}-backup-${var.env_type}"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "backup.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "backup" {
  for_each = var.backup_enabled ? toset([
    "arn:aws:iam::aws:policy/service-role/AWSBackupServiceRolePolicyForBackup",
    "arn:aws:iam::aws:policy/service-role/AWSBackupServiceRolePolicyForRestores",
  ]) : toset([])

  role       = aws_iam_role.backup[0].name
  policy_arn = each.value
}

# The table and the vault are encrypted with the CMK.
resource "aws_iam_role_policy" "backup_kms" {
  count = var.backup_enabled ? 1 : 0

  name = "UseTableKey"
  role = aws_iam_role.backup[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["kms:Decrypt", "kms:GenerateDataKey", "kms:DescribeKey", "kms:CreateGrant"]
      Resource = var.kms_key_arn
    }]
  })
}

resource "aws_backup_selection" "this" {
  count = var.backup_enabled ? 1 : 0

  name         = local.table_name
  plan_id      = aws_backup_plan.this[0].id
  iam_role_arn = aws_iam_role.backup[0].arn
  resources    = [aws_dynamodb_table.this.arn]
}
