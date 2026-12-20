output "event_bus_name" {
  description = "Main event bus name."
  value       = module.event_bus.bus_name
}

output "event_bus_arn" {
  description = "Main event bus ARN."
  value       = module.event_bus.bus_arn
}

output "error_topic_arn" {
  description = "Internal errors topic ARN (alarm destination)."
  value       = module.errors_topic.topic_arn
}

output "history_queue_name" {
  description = "History queue name."
  value       = module.history_queue.queue_name
}

output "history_queue_arn" {
  description = "History queue ARN."
  value       = module.history_queue.queue_arn
}
