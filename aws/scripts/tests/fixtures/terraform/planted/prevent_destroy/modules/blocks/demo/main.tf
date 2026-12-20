resource "aws_dynamodb_table" "table" {
  name = "t"

  lifecycle {
    prevent_destroy = true
  }
}
