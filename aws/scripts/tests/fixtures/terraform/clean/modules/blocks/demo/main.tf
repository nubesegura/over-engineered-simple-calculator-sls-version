data "aws_iam_policy" "boundary" {
  name = var.permissions_boundary_name
}

resource "aws_iam_role" "this" {
  name                 = "iamr-${var.region_code}-${var.context}-${var.service}-${var.env_type}"
  permissions_boundary = data.aws_iam_policy.boundary.arn
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "this" {
  name = "iamp-${var.region_code}-${var.context}-${var.service}-${var.env_type}"
  role = aws_iam_role.this.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Sid = "WriteOwnLogs", Effect = "Allow", Action = ["logs:PutLogEvents"], Resource = "*" }]
  })
}

# Comments may name forbidden things: aws_backup_vault, prevent_destroy, "prod", oecalc.
variable "protection_profile" {
  type        = string
  description = "Profile such as strict or disposable, e.g. oecalc in prod, us-east-2"
  default     = "disposable"
}
