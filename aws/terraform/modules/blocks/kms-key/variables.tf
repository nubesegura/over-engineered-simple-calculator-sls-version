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

variable "deletion_window_days" {
  type        = number
  description = "Waiting period before a scheduled key deletion takes effect, 7 to 30 days."

  validation {
    condition     = var.deletion_window_days >= 7 && var.deletion_window_days <= 30 && floor(var.deletion_window_days) == var.deletion_window_days
    error_message = "deletion_window_days must be a whole number from 7 to 30."
  }
}

variable "via_services" {
  type        = list(string)
  description = "Short names of the services allowed through kms:ViaService, for example the queue, topic and table services."

  validation {
    condition     = alltrue([for s in var.via_services : can(regex("^[a-z0-9-]+$", s))])
    error_message = "via_services must hold short lowercase service names."
  }
}

variable "service_producers" {
  type        = list(string)
  description = "Service principals that produce encrypted data with the key (for example the events and alarms services)."

  validation {
    condition     = alltrue([for s in var.service_producers : can(regex("^[a-z0-9-]+[.]amazonaws[.]com$", s))])
    error_message = "service_producers must hold service principals."
  }
}

variable "description" {
  type        = string
  description = "Description of the key."

  validation {
    condition     = length(var.description) > 0 && length(var.description) <= 256
    error_message = "description must have 1 to 256 characters."
  }
}
