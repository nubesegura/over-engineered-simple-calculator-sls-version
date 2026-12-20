# Post-apply checks (design 4.x, Req 6.8). A failed check is a warning, never an error. A check block holds one
# scoped data source, so the key state and the alias are two checks.
check "kms_key_state" {
  data "aws_kms_key" "this" {
    key_id = module.kms_key.key_id
  }

  assert {
    condition     = data.aws_kms_key.this.key_state == "Enabled"
    error_message = "The main key is not in the Enabled state."
  }
}

check "kms_alias_target" {
  data "aws_kms_alias" "this" {
    name = module.kms_key.alias_name
  }

  assert {
    condition     = data.aws_kms_alias.this.target_key_arn == module.kms_key.key_arn
    error_message = "The key alias does not point to the main key."
  }
}
