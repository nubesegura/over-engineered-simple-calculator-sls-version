# Messaging component: rows M1-M10 as wired by the component (the policies and resources are tested in the blocks).
mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "000000000000" }
  }
  mock_data "aws_region" {
    defaults = { region = "us-east-2" }
  }
  mock_data "aws_partition" {
    defaults = { partition = "aws", dns_suffix = "amazonaws.com" }
  }
}

variables {
  context                = "demo"
  region_code            = "useast2"
  env_type               = "dev"
  kms_key_arn            = "arn:aws:kms:us-east-2:000000000000:key/00000000-0000-0000-0000-000000000000"
  archive_retention_days = 14
  alert_email            = ""
  calculation_event      = { source = "calculator.core", detail_type = "CalculationPerformed" }
  internal_error_event   = { source = "calculator.errors", detail_type = "InternalErrorOccurred" }
  history_queue = {
    visibility_timeout_seconds = 60
    retention_seconds          = 345600
    max_receive_count          = 3
  }
}

run "names_and_outputs" {
  command = plan

  assert {
    condition     = output.event_bus_name == "evb-useast2-demo-dev" && output.event_bus_arn == "arn:aws:events:us-east-2:000000000000:event-bus/evb-useast2-demo-dev"
    error_message = "M1: bus name and ARN"
  }
  assert {
    condition     = output.error_topic_arn == "arn:aws:sns:us-east-2:000000000000:sns-useast2-demo-internal-errors-dev"
    error_message = "M2: topic ARN"
  }
  assert {
    condition     = output.history_queue_name == "sqs-useast2-demo-history-dev" && output.history_queue_arn == "arn:aws:sqs:us-east-2:000000000000:sqs-useast2-demo-history-dev"
    error_message = "M6: history queue name and ARN"
  }
}

run "topic_wiring" {
  command = plan

  assert {
    condition     = module.errors_topic.effective_settings.kms_key_id == "00000000-0000-0000-0000-000000000000"
    error_message = "the topic gets the key id cut from the ARN, as the template passes it"
  }
  assert {
    condition     = module.errors_topic.effective_settings.policy_id == "InternalErrorsTopicPolicy" && module.errors_topic.effective_settings.policy_sids == ["AllowEventBridgeRule", "AllowCloudWatchAlarms", "DenyInsecureTransport"]
    error_message = "M2: policy of the template"
  }
  assert {
    condition     = module.errors_topic.effective_settings.has_subscription == false
    error_message = "M3: an empty address creates no subscription"
  }
}

run "rules_wiring" {
  command = plan

  assert {
    condition     = module.internal_errors_rule.effective_settings.target_id == "SnsErrorsTarget" && module.internal_errors_rule.effective_settings.transformer == 0
    error_message = "M4: target Id SnsErrorsTarget, no input transformer"
  }
  assert {
    condition     = module.internal_errors_rule.effective_settings.description == "Capture internal errors and route to SNS"
    error_message = "M4: description"
  }
  assert {
    condition     = module.internal_errors_rule.effective_settings.max_age == 86400 && module.internal_errors_rule.effective_settings.max_retries == 185
    error_message = "M4: retry 86400 s / 185"
  }
  assert {
    condition     = jsondecode(module.internal_errors_rule.effective_settings.event_pattern) == { source = ["calculator.errors"], detail-type = ["InternalErrorOccurred"] }
    error_message = "M4: pattern from the input"
  }
  assert {
    condition     = module.internal_errors_rule.effective_settings.target_arn == output.error_topic_arn && module.internal_errors_rule.effective_settings.dlq_arn == "arn:aws:sqs:us-east-2:000000000000:sqs-useast2-demo-alerts-dlq-dev"
    error_message = "M4: topic target with the alerts dead-letter queue"
  }
  assert {
    condition     = module.calculation_rule.rule_name == "evr-useast2-demo-calc-performed-dev"
    error_message = "M5: name calc-performed"
  }
  assert {
    condition     = module.calculation_rule.effective_settings.description == "Routes CalculationPerformed events from calculator.core to SQS history"
    error_message = "M5: description of the template"
  }
  assert {
    condition     = module.calculation_rule.effective_settings.target_id == "SqsHistoryTarget" && module.calculation_rule.effective_settings.max_age == 3600 && module.calculation_rule.effective_settings.max_retries == 10
    error_message = "M5: target Id and retry 3600 s / 10"
  }
  assert {
    condition     = module.calculation_rule.effective_settings.target_arn == output.history_queue_arn && module.calculation_rule.effective_settings.dlq_arn == "arn:aws:sqs:us-east-2:000000000000:sqs-useast2-demo-history-dlq-dev"
    error_message = "M5: history queue target with the history dead-letter queue"
  }
  assert {
    condition     = jsondecode(module.calculation_rule.effective_settings.event_pattern) == { source = ["calculator.core"], detail-type = ["CalculationPerformed"] }
    error_message = "M5: pattern from the input"
  }
}

run "queues_wiring" {
  command = plan

  assert {
    condition     = module.history_queue.effective_settings.visibility_timeout == 60 && module.history_queue.effective_settings.retention_seconds == 345600
    error_message = "M6: visibility 60 and retention 345600"
  }
  assert {
    condition     = module.history_queue.effective_settings.redrive_max_count == 3 && module.history_queue.effective_settings.redrive_dlq_arn == "arn:aws:sqs:us-east-2:000000000000:sqs-useast2-demo-history-dlq-dev"
    error_message = "M6: maxReceiveCount 3 to the history DLQ"
  }
  assert {
    condition     = module.history_queue.effective_settings.policy_sids == ["AllowEventsRule", "DenyInsecureTransport"]
    error_message = "M8: Sids of the history queue policy"
  }
  assert {
    condition     = module.history_dlq.effective_settings.policy_sids == ["AllowCalculationPerformedRuleDeadLetters", "DenyInsecureTransport"] && module.alerts_dlq.effective_settings.policy_sids == ["AllowInternalErrorsRuleDeadLetters", "DenyInsecureTransport"]
    error_message = "M8: Sids of the DLQ policies"
  }
  assert {
    condition     = module.history_dlq.effective_settings.retention_seconds == 1209600 && module.alerts_dlq.effective_settings.retention_seconds == 1209600
    error_message = "M7: DLQ retention 1209600"
  }
  assert {
    condition     = module.history_dlq.effective_settings.redrive_dlq_arn == null && module.alerts_dlq.effective_settings.redrive_dlq_arn == null
    error_message = "M7: DLQs have no redrive"
  }
  assert {
    condition = alltrue([
      for q in [module.history_queue, module.history_dlq, module.alerts_dlq] :
      q.effective_settings.max_message_size == 1048576 && q.effective_settings.kms_reuse_seconds == 300 && q.effective_settings.kms_key_id == "00000000-0000-0000-0000-000000000000"
    ])
    error_message = "M9: size 1048576 on the three queues; the key id and the reuse period of the template"
  }
}

run "dlq_alarms_wiring" {
  command = plan

  assert {
    condition     = module.alerts_dlq.effective_settings.alarm_name == "alrm-useast2-demo-alerts-dlq-not-empty-dev" && module.history_dlq.effective_settings.alarm_name == "alrm-useast2-demo-history-dlq-not-empty-dev"
    error_message = "M10: alarm names"
  }
  assert {
    condition     = module.alerts_dlq.effective_settings.alarm_description == "Internal error alerts could not be delivered to sns-useast2-demo-internal-errors-dev"
    error_message = "M10: alerts alarm description of the template"
  }
  assert {
    condition     = module.history_dlq.effective_settings.alarm_description == "Messages found in DLQ sqs-useast2-demo-history-dlq-dev"
    error_message = "M10: history alarm description of the template"
  }
  assert {
    condition     = module.history_queue.effective_settings.alarm_name == null
    error_message = "the history queue has no alarm"
  }
}

run "subscription_for_a_real_address" {
  command = plan

  variables {
    alert_email = "oncall@calc-fixture.dev"
  }

  assert {
    condition     = module.errors_topic.effective_settings.has_subscription == true
    error_message = "M3: one subscription for a real address"
  }
}

run "example_com_address_is_rejected" {
  command = plan

  variables {
    alert_email = "alerts-dev@example.com"
  }

  expect_failures = [var.alert_email]
}

run "example_org_address_is_rejected" {
  command = plan

  variables {
    alert_email = "x@example.org"
  }

  expect_failures = [var.alert_email]
}

run "reserved_test_domain_is_rejected" {
  command = plan

  variables {
    alert_email = "ops@mail.example.net"
  }

  expect_failures = [var.alert_email]
}

run "two_addresses_are_rejected" {
  command = plan

  variables {
    alert_email = "oncall@calc-fixture.dev,second@calc-fixture.dev"
  }

  expect_failures = [var.alert_email]
}

# M6: a receive count of zero would send every message to the dead-letter queue at once.
run "history_queue_needs_a_positive_receive_count" {
  command = plan

  variables {
    history_queue = {
      visibility_timeout_seconds = 60
      retention_seconds          = 345600
      max_receive_count          = 0
    }
  }

  expect_failures = [var.history_queue]
}
