output "rule_name" {
  description = "Rule name."
  value       = aws_cloudwatch_event_rule.this.name
}

output "rule_arn" {
  description = "Rule ARN, computed from the names so policies never form a cycle."
  value       = local.rule_arn
}

output "effective_settings" {
  description = "Settings the rule was configured with (read by the unit tests of the components)."
  value = {
    description   = aws_cloudwatch_event_rule.this.description
    event_pattern = aws_cloudwatch_event_rule.this.event_pattern
    target_id     = aws_cloudwatch_event_target.this.target_id
    target_arn    = aws_cloudwatch_event_target.this.arn
    max_age       = var.target.max_age
    max_retries   = var.target.max_retries
    dlq_arn       = var.target.dlq_arn
    transformer   = length(aws_cloudwatch_event_target.this.input_transformer)
  }
}
