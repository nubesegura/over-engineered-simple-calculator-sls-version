resource "aws_iam_role" "inline_managed" {
  name                 = "iamr-${var.region_code}-${var.context}-a-${var.env_type}"
  permissions_boundary = data.aws_iam_policy.boundary.arn
  managed_policy_arns  = ["arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"]
  assume_role_policy   = "{}"
}

resource "aws_iam_role_policy_attachment" "basic" {
  role       = aws_iam_role.inline_managed.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_policy_attachment" "legacy" {
  name       = "legacy"
  roles      = [aws_iam_role.inline_managed.name]
  policy_arn = "arn:aws:iam::aws:policy/AWSXRayDaemonWriteAccess"
}
