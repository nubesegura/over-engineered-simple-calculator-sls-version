variable "service_name" {
  type        = string
  description = "Name of the microservice"
}

variable "context" {
  type        = string
  description = "Functional context shared by every resource of the project (naming convention segment)"

  validation {
    condition     = can(regex("^[a-z0-9]+$", var.context))
    error_message = "context must contain only lowercase letters and digits."
  }
}

variable "env_type" {
  type        = string
  description = "Environment tier; always the last segment of every resource name"

  validation {
    condition     = contains(["dev", "qa", "prod"], var.env_type)
    error_message = "env_type must be dev, qa or prod."
  }
}

variable "source_dir" {
  type        = string
  description = "Path to the python source code to zip and deploy"
}

variable "handler" {
  type        = string
  default     = "handler.handler"
  description = "Entrypoint of the function (<module>.<function>)"
}

variable "memory_size" {
  type        = number
  default     = 128
  description = "Memory in MB (CPU scales with it)"
}

variable "timeout" {
  type        = number
  default     = 5
  description = "Maximum duration of an invocation in seconds"
}

variable "environment_variables" {
  type        = map(string)
  default     = {}
  description = "Environment variables of the function (never secrets)"
}

variable "extra_environment_variables" {
  type        = map(string)
  default     = {}
  description = "Additional environment variables merged into environment_variables (service-specific, never secrets)"
}

variable "iam_policy_statements" {
  type        = any
  default     = []
  description = "List of IAM policy statements to attach to the Lambda role"
}

variable "extra_iam_policy_statements" {
  type        = any
  default     = []
  description = "Additional statements concatenated to iam_policy_statements (service-specific permissions)"
}

variable "vpc_config" {
  type = object({
    subnet_ids         = list(string)
    security_group_ids = list(string)
  })
  default     = null
  description = "Subnets and security groups when the function must run inside a VPC (null = outside any VPC)"
}

variable "sqs_event_source" {
  type = object({
    queue_arn                          = string
    batch_size                         = optional(number, 10)
    maximum_batching_window_in_seconds = optional(number, 5)
    maximum_concurrency                = optional(number, 5)
  })
  default     = null
  description = "SQS queue that triggers the function (with ReportBatchItemFailures); null = no trigger"

  validation {
    condition     = var.sqs_event_source == null || try(var.sqs_event_source.maximum_concurrency >= 2, false)
    error_message = "maximum_concurrency must be >= 2 (AWS minimum)."
  }
}

variable "alarm_topic_arn" {
  type        = string
  description = "SNS topic for the error and throttle alarms"
}

variable "log_retention_days" {
  type        = number
  default     = 14
  description = "Retention of the function log group"
}

variable "kms_key_arn" {
  type        = string
  description = "KMS key that encrypts the function log group"
}

variable "layers" {
  type        = list(string)
  default     = []
  description = "Layer ARNs with the pinned third-party dependencies"
}

variable "enable_xray" {
  type        = bool
  default     = false
  description = "Active X-Ray tracing (Lambda + Powertools Tracer). Enabled per environment (prod)"
}
