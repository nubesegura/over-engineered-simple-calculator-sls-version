locals {
  env_vars = read_terragrunt_config(find_in_parent_folders("env.hcl"))
}

terraform {
  source = "${get_repo_root()}/aws/terraform/modules/sqs-with-dlq"
}

dependency "security" {
  config_path = "../security"
  mock_outputs = {
    kms_key_arn = "arn:aws:kms:us-east-1:111122223333:key/mock-kms-key"
  }
}

dependency "messaging" {
  config_path = "../messaging"
  mock_outputs = {
    error_topic_arn = "arn:aws:sns:us-east-1:111122223333:mock-topic"
    event_bus_name  = "mock-bus"
  }
}

inputs = {
  descriptor      = "history"
  kms_key_arn     = dependency.security.outputs.kms_key_arn
  alarm_topic_arn = dependency.messaging.outputs.error_topic_arn

  # Must be >= 6 x the history-writer timeout (10 s).
  visibility_timeout_seconds = 60

  # The CalculationPerformed events published by calc-* reach this queue.
  # source and detail-type must match EventBridgePublisher (calculator_core).
  eventbridge_subscription = {
    event_bus_name = dependency.messaging.outputs.event_bus_name
    event_pattern = {
      source      = ["calculator.core"]
      detail-type = ["CalculationPerformed"]
    }
  }
}
