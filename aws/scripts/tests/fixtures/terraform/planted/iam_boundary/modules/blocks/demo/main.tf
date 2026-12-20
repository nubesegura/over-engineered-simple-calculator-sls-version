resource "aws_iam_role" "no_boundary" {
  name               = "iamr-${var.region_code}-${var.context}-a-${var.env_type}"
  assume_role_policy = "{}"
}

resource "aws_iam_role" "literal_boundary" {
  name                 = "iamr-${var.region_code}-${var.context}-b-${var.env_type}"
  permissions_boundary = "arn:aws:iam::aws:policy/PowerUserAccess"
  assume_role_policy   = "{}"
}
