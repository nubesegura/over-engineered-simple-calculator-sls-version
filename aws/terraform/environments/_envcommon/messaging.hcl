# Messaging unit: event bus, errors topic, history queue, rules. Counterpart of the MessagingStack nested
# stack. The support e-mail is not read here: it reaches the component only as TF_VAR_alert_email.
locals {
  env_vars = read_terragrunt_config(find_in_parent_folders("env.hcl"))

  # Mocks serve only offline validation; a deploy never plans with mocks (see TG_ALLOW_MOCKS).
  mock_commands = get_env("TG_ALLOW_MOCKS", "false") == "true" ? ["validate", "plan", "show"] : ["validate"]
  mock_account  = format("%012d", 0)
}

terraform {
  source = "${get_repo_root()}/aws/terraform//modules/components/messaging"
}

dependency "security" {
  config_path = "../security"

  mock_outputs_allowed_terraform_commands = local.mock_commands
  mock_outputs = {
    kms_key_arn = format("arn:aws:kms:%s:%s:key/mock-key", local.env_vars.locals.aws_region, local.mock_account)
  }
}

inputs = {
  kms_key_arn            = dependency.security.outputs.kms_key_arn
  archive_retention_days = local.env_vars.locals.event_archive_retention_days

  # source and detail-type must match the publishers of calculator_core.
  calculation_event    = { source = "calculator.core", detail_type = "CalculationPerformed" }
  internal_error_event = { source = "calculator.errors", detail_type = "InternalErrorOccurred" }

  # The visibility timeout must be at least six times the history-writer timeout (10 s).
  history_queue = {
    visibility_timeout_seconds = 60
    retention_seconds          = 345600
    max_receive_count          = 3
  }
}
