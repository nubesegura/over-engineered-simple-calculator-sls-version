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

variable "name_descriptor" {
  type        = string
  description = "Kebab-case descriptor that identifies the resource inside the workload (naming segment)."

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{0,31}(-[a-z0-9]{1,32})*$", var.name_descriptor))
    error_message = "name_descriptor must be lowercase kebab-case."
  }
}

variable "description" {
  type        = string
  description = "Rule description."

  validation {
    condition     = length(var.description) > 0 && length(var.description) <= 512
    error_message = "description must have 1 to 512 characters."
  }
}

variable "bus_name" {
  type        = string
  description = "Name of the event bus."

  validation {
    condition     = length(var.bus_name) > 0
    error_message = "bus_name must not be empty."
  }
}

variable "event_pattern" {
  type        = map(list(string))
  description = "Event pattern: attribute name to the list of accepted values."

  validation {
    condition     = length(var.event_pattern) > 0
    error_message = "event_pattern must not be empty."
  }
}

variable "target" {
  type        = object({ id = string, arn = string, max_age = number, max_retries = number, dlq_arn = string })
  description = "Single target with its retry policy and dead-letter queue."

  validation {
    condition     = can(regex("^[A-Za-z0-9_-]{1,64}$", var.target.id))
    error_message = "target.id must be 1 to 64 letters, digits, dash or underscore."
  }

  validation {
    condition     = can(regex("^arn:aws[a-z-]*:[a-z0-9-]+:[a-z0-9-]*:[0-9]{12}:.+$", var.target.arn)) && can(regex("^arn:aws[a-z-]*:sqs:[a-z0-9-]*:[0-9]{12}:.+$", var.target.dlq_arn))
    error_message = "target.arn must be an ARN and target.dlq_arn an SQS ARN."
  }

  validation {
    condition     = var.target.max_age >= 60 && var.target.max_age <= 86400 && var.target.max_retries >= 0 && var.target.max_retries <= 185
    error_message = "retry policy: max_age 60 to 86400 seconds, max_retries 0 to 185."
  }
}
