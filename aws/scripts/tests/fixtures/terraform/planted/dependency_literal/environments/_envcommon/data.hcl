dependency "kms" {
  config_path = "../kms"

  mock_outputs = {
    key_arn = "arn:aws:kms:us-east-2:123456789012:key/mock-key"
  }
}

inputs = {
  kms_key_arn = "arn:aws:kms:us-east-2:210987654321:key/copied-by-hand"
  owner       = "210987654321"
  other       = dependency.kms.outputs.key_arn
}
