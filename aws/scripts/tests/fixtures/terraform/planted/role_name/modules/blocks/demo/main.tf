resource "aws_iam_role" "old_prefix" {
  name                 = "role-${var.region_code}-${var.context}-a-${var.env_type}"
  permissions_boundary = data.aws_iam_policy.boundary.arn
  assume_role_policy   = "{}"
}

resource "aws_iam_role" "no_env" {
  name                 = "iamr-${var.region_code}-${var.context}-a"
  permissions_boundary = data.aws_iam_policy.boundary.arn
  assume_role_policy   = "{}"
}

resource "aws_iam_role" "no_region" {
  name                 = "iamr-${var.context}-a-${var.env_type}"
  permissions_boundary = data.aws_iam_policy.boundary.arn
  assume_role_policy   = "{}"
}
