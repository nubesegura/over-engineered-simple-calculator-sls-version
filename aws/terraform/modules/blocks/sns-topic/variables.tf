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
  description = "Key id or ARN of the customer managed key that encrypts the topic."

  validation {
    condition     = length(var.kms_key_id) > 0
    error_message = "kms_key_id must not be empty."
  }
}

variable "publisher_rule_arns" {
  type        = list(string)
  description = "ARNs of the event rules allowed to publish to the topic."
  default     = []

  validation {
    condition     = alltrue([for a in var.publisher_rule_arns : can(regex("^arn:aws[a-z-]*:events:[a-z0-9-]*:[0-9]{12}:.+$", a))])
    error_message = "publisher_rule_arns must be an ARN of the events service."
  }
}

variable "allow_cloudwatch_alarms" {
  type        = bool
  description = "Allow the alarms service of this account to publish."
  default     = false
}

variable "email_endpoint" {
  type        = string
  description = "E-mail address of the subscription; null creates no subscription."
  default     = null
  sensitive   = true

  validation {
    condition     = var.email_endpoint == null ? true : (can(regex("^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+([.][A-Za-z0-9-]+)*[.][A-Za-z]{2,}$", var.email_endpoint)) && !can(regex("@([^@]+[.])?(example[.](com|org|net)|example|test|invalid)$", lower(var.email_endpoint))))
    error_message = "email_endpoint must be null or one real address (reserved example domains are refused)."
  }
}
