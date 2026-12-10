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

variable "alert_email" {
  type        = string
  description = "Email address for SNS subscription (alerts)"
}

variable "kms_key_arn" {
  type        = string
  description = "KMS key ARN for encrypting the SNS topic and the alerts DLQ"
}

variable "archive_retention_days" {
  type        = number
  description = "Retention days for the EventBridge archive (per environment)"
}
