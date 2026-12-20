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

variable "kms_key_arn" {
  type        = string
  description = "ARN of the main customer managed key."

  validation {
    condition     = can(regex("^arn:aws[a-z-]*:kms:[a-z0-9-]*:[0-9]{12}:.+$", var.kms_key_arn))
    error_message = "kms_key_arn must be an ARN of the kms service."
  }
}

variable "alarm_topic_arn" {
  type        = string
  description = "ARN of the topic notified by the throttle alarms."

  validation {
    condition     = can(regex("^arn:aws[a-z-]*:sns:[a-z0-9-]*:[0-9]{12}:.+$", var.alarm_topic_arn))
    error_message = "alarm_topic_arn must be an ARN of the sns service."
  }
}

variable "table_descriptor" {
  type        = string
  description = "Kebab-case descriptor that identifies the resource inside the workload (naming segment)."

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{0,31}(-[a-z0-9]{1,32})*$", var.table_descriptor))
    error_message = "table_descriptor must be lowercase kebab-case."
  }
}

variable "hash_key" {
  type        = string
  description = "Partition key attribute of the table."

  validation {
    condition     = length(var.hash_key) > 0
    error_message = "hash_key must not be empty."
  }
}

variable "attributes" {
  type        = list(object({ name = string, type = string }))
  description = "Attribute definitions of the table and its indexes."

  validation {
    condition     = length(var.attributes) > 0
    error_message = "attributes must not be empty."
  }
}

variable "global_secondary_indexes" {
  type        = list(object({ name = string, hash_key = string, range_key = optional(string) }))
  description = "Global secondary indexes of the table."
  default     = []

  validation {
    condition     = alltrue([for g in var.global_secondary_indexes : length(g.name) > 0 && contains([for a in var.attributes : a.name], g.hash_key)])
    error_message = "each index needs a name and a key declared in attributes."
  }
}

variable "point_in_time_recovery" {
  type        = bool
  description = "Continuous backups; required outside the disposable profile."

  validation {
    condition     = var.protection_profile == "disposable" || var.point_in_time_recovery
    error_message = "point_in_time_recovery must be true unless the profile is disposable."
  }
}

variable "deletion_protection" {
  type        = bool
  description = "Deletion protection; required by the strict profile, off in the disposable profile, lifted only by the release profile."

  validation {
    condition     = var.protection_profile != "disposable" || !var.deletion_protection
    error_message = "deletion_protection must be false in the disposable profile."
  }

  validation {
    condition     = contains(["disposable", "release"], var.protection_profile) || var.deletion_protection
    error_message = "deletion_protection must be true in the strict profile."
  }
}

variable "contributor_insights" {
  type        = bool
  description = "Contributor Insights; required outside the disposable profile."

  validation {
    condition     = var.protection_profile == "disposable" || var.contributor_insights
    error_message = "contributor_insights must be true unless the profile is disposable."
  }
}
