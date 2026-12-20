# Reduced copy of the root file: only the runtime reads matter to the hygiene checks.
locals {
  state_bucket = get_env("TG_STATE_BUCKET")
  account_id   = get_env("AWS_ACCOUNT_ID")
}
