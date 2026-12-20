output "topic_name" {
  description = "Topic name."
  value       = aws_sns_topic.this.name
}

output "topic_arn" {
  description = "Topic ARN."
  value       = local.topic_arn
}

output "effective_settings" {
  description = "Settings the topic was configured with (read by the unit tests of the components)."
  value = {
    kms_key_id       = aws_sns_topic.this.kms_master_key_id
    policy_id        = local.policy_id
    policy_sids      = [for s in local.topic_policy.Statement : s.Sid]
    has_subscription = local.has_subscription
  }
}
