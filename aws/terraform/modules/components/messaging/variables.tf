variable "context" {
  type        = string
  description = "Functional context shared by every resource of the workload (naming segment)."

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{1,15}$", var.context))
    error_message = "context must be 2 to 16 lowercase letters or digits and start with a letter."
  }
}

variable "region_code" {
  type        = string
  description = "Region code without dashes (naming segment)."

  validation {
    condition     = can(regex("^[a-z]{2}[a-z0-9]{4,12}$", var.region_code))
    error_message = "region_code must be a Region name without dashes, for example the 6 to 14 characters of a Region."
  }
}

variable "env_type" {
  type        = string
  description = "Environment type, always the last segment of every name."

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{1,15}$", var.env_type))
    error_message = "env_type must be 2 to 16 lowercase letters or digits and start with a letter."
  }
}

variable "kms_key_arn" {
  type        = string
  description = "ARN of the main customer managed key."

  validation {
    condition     = can(regex("^arn:aws[a-z-]*:kms:[a-z0-9-]*:[0-9]{12}:.+$", var.kms_key_arn))
    error_message = "kms_key_arn must be an ARN of the kms service."
  }
}

variable "archive_retention_days" {
  type        = number
  description = "Days the event archive keeps events."

  validation {
    condition     = var.archive_retention_days >= 0 && var.archive_retention_days <= 3650 && floor(var.archive_retention_days) == var.archive_retention_days
    error_message = "archive_retention_days must be a whole number from 0 to 3650."
  }
}

variable "alert_email" {
  type        = string
  description = "Support e-mail of the alerts subscription; an empty string creates no subscription. Passed only as TF_VAR_alert_email, never from a tracked file."
  sensitive   = true
  nullable    = false

  validation {
    condition     = var.alert_email == "" || (can(regex("^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+([.][A-Za-z0-9-]+)*[.][A-Za-z]{2,}$", var.alert_email)) && !can(regex("@([^@]+[.])?(example[.](com|org|net)|example|test|invalid)$", lower(var.alert_email))))
    error_message = "alert_email must be empty or one real address (reserved example domains are refused)."
  }
}

variable "calculation_event" {
  type        = object({ source = string, detail_type = string })
  description = "Event that the history queue receives (source and detail type)."

  validation {
    condition     = length(var.calculation_event.source) > 0 && length(var.calculation_event.detail_type) > 0
    error_message = "calculation_event needs a source and a detail_type."
  }
}

variable "internal_error_event" {
  type        = object({ source = string, detail_type = string })
  description = "Event that the errors topic receives (source and detail type)."

  validation {
    condition     = length(var.internal_error_event.source) > 0 && length(var.internal_error_event.detail_type) > 0
    error_message = "internal_error_event needs a source and a detail_type."
  }
}

variable "history_queue" {
  type        = object({ visibility_timeout_seconds = number, retention_seconds = number, max_receive_count = number })
  description = "Settings of the history queue; its visibility timeout must be at least six times the consumer timeout."

  validation {
    condition     = var.history_queue.visibility_timeout_seconds >= 1 && var.history_queue.retention_seconds >= 60 && var.history_queue.max_receive_count >= 1
    error_message = "history_queue needs positive timeout, retention and max_receive_count."
  }
}
