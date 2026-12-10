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

variable "descriptor" {
  type        = string
  description = "Descriptor segment of the resource names (e.g. history)"
}

variable "visibility_timeout_seconds" {
  type        = number
  description = "Visibility timeout of the main queue (>= 6 x the consumer Lambda timeout)"
  default     = 30
}

variable "max_receive_count" {
  type        = number
  description = "Receives before a message is moved to the DLQ"
  default     = 5
}

variable "alarm_topic_arn" {
  type        = string
  description = "SNS Topic ARN for DLQ alarms"
}

variable "kms_key_arn" {
  type        = string
  description = "KMS Key ARN for queue encryption"
}

variable "eventbridge_subscription" {
  type = object({
    event_bus_name = string
    event_pattern  = any
  })
  default     = null
  description = "If set, creates an EventBridge rule on the bus that delivers matching events to the queue"
}
