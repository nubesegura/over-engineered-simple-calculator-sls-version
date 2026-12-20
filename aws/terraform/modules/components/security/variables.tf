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

variable "protection_profile" {
  type        = string
  description = "Protection profile computed by the root configuration: disposable, strict or release."

  validation {
    condition     = contains(["disposable", "strict", "release"], var.protection_profile)
    error_message = "protection_profile must be disposable, strict or release."
  }
}

variable "kms_deletion_window_days" {
  type        = number
  description = "Waiting period before a scheduled key deletion takes effect, 7 to 30 days; 30 outside the disposable profile."

  validation {
    condition     = var.kms_deletion_window_days >= 7 && var.kms_deletion_window_days <= 30 && floor(var.kms_deletion_window_days) == var.kms_deletion_window_days
    error_message = "kms_deletion_window_days must be a whole number from 7 to 30."
  }

  validation {
    condition     = var.protection_profile == "disposable" || var.kms_deletion_window_days == 30
    error_message = "kms_deletion_window_days must be 30 unless the profile is disposable."
  }
}
