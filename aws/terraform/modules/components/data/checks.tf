# Post-apply checks (design 4.x, Req 6.8). A failed check is a warning, never an error: it reports a drift of the
# table from the protection profile after the apply. The data source is read after the table exists.
check "table_protection" {
  data "aws_dynamodb_table" "this" {
    name = module.table.table_name
  }

  assert {
    condition     = data.aws_dynamodb_table.this.deletion_protection_enabled == var.deletion_protection
    error_message = "Deletion protection of the table differs from the protection profile (expected ${var.deletion_protection})."
  }

  assert {
    condition     = try(data.aws_dynamodb_table.this.point_in_time_recovery[0].enabled, false) == var.point_in_time_recovery
    error_message = "Point-in-time recovery of the table differs from the protection profile (expected ${var.point_in_time_recovery})."
  }
}
