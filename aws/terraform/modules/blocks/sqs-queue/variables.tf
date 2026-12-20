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

variable "descriptor" {
  type        = string
  description = "Kebab-case descriptor that identifies the resource inside the workload (naming segment)."

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{0,31}(-[a-z0-9]{1,32})*$", var.descriptor))
    error_message = "descriptor must be lowercase kebab-case."
  }
}

variable "kms_key_id" {
  type        = string
  description = "Key id or ARN of the customer managed key that encrypts the queue."

  validation {
    condition     = length(var.kms_key_id) > 0
    error_message = "kms_key_id must not be empty."
  }
}

variable "visibility_timeout" {
  type        = number
  description = "Visibility timeout in seconds."
  default     = 30

  validation {
    condition     = var.visibility_timeout >= 0 && var.visibility_timeout <= 43200
    error_message = "visibility_timeout must be from 0 to 43200 seconds."
  }
}

variable "retention_seconds" {
  type        = number
  description = "Message retention in seconds."
  default     = 345600

  validation {
    condition     = var.retention_seconds >= 60 && var.retention_seconds <= 1209600
    error_message = "retention_seconds must be from 60 to 1209600."
  }
}

variable "redrive" {
  type        = object({ dlq_arn = string, max_receive_count = number })
  description = "Redrive to a dead-letter queue; null for none."
  default     = null

  validation {
    condition     = var.redrive == null ? true : (can(regex("^arn:aws[a-z-]*:sqs:[a-z0-9-]*:[0-9]{12}:.+$", var.redrive.dlq_arn)) && var.redrive.max_receive_count >= 1 && var.redrive.max_receive_count <= 1000)
    error_message = "redrive needs an SQS ARN and a max_receive_count from 1 to 1000."
  }
}

variable "allow_rules" {
  type        = list(object({ sid = string, rule_arn = string }))
  description = "Event rules allowed to send messages to the queue, one policy statement each."
  default     = []

  validation {
    condition     = alltrue([for r in var.allow_rules : can(regex("^[A-Za-z0-9]+$", r.sid)) && can(regex("^arn:aws[a-z-]*:events:[a-z0-9-]*:[0-9]{12}:rule/.+$", r.rule_arn))])
    error_message = "every allow_rules entry needs an alphanumeric sid and an event rule ARN."
  }
}

variable "alarm" {
  type        = object({ topic_arn = string, description = string })
  description = "Alarm on a not-empty queue (used for dead-letter queues); null for none."
  default     = null

  validation {
    condition     = var.alarm == null ? true : (can(regex("^arn:aws[a-z-]*:sns:[a-z0-9-]*:[0-9]{12}:.+$", var.alarm.topic_arn)) && length(var.alarm.description) > 0)
    error_message = "alarm needs an SNS topic ARN and a description."
  }
}
