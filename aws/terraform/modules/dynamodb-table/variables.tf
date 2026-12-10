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

variable "hash_key" {
  type        = string
  description = "Partition key attribute of the table"
}

variable "range_key" {
  type        = string
  default     = null
  description = "Sort key attribute of the table (null = partition key only)"
}

variable "attributes" {
  type = list(object({
    name = string
    type = string
  }))
  description = "Key attributes of the table and its indexes (only keys are declared in DynamoDB)"

  validation {
    condition     = alltrue([for attribute in var.attributes : contains(["S", "N", "B"], attribute.type)])
    error_message = "Attribute types must be S, N or B."
  }
}

variable "global_secondary_indexes" {
  type = list(object({
    name               = string
    hash_key           = string
    range_key          = optional(string)
    projection_type    = optional(string, "ALL")
    non_key_attributes = optional(list(string))
  }))
  default     = []
  description = "Global secondary indexes. Their key attributes must be declared in `attributes`"
}

variable "kms_key_arn" {
  type        = string
  description = "Customer managed KMS key used for server-side encryption"
}

variable "point_in_time_recovery" {
  type        = bool
  default     = true
  description = "Continuous backups with restore to any second of the last 35 days"
}

variable "deletion_protection" {
  type        = bool
  default     = false
  description = "Block deletion of the table (enable where data must survive a destroy)"
}

variable "ttl_attribute" {
  type        = string
  default     = null
  description = "Attribute with an epoch-seconds expiry; null disables TTL"
}

variable "alarm_topic_arn" {
  type        = string
  description = "SNS topic ARN for the throttling alarms"
}

variable "backup_enabled" {
  type        = bool
  default     = false
  description = "Cover the table with an AWS Backup plan (DDB-10; on in prod)"
}

variable "backup_retention_days" {
  type        = number
  default     = 35
  description = "Days each daily AWS Backup recovery point is kept"
}

variable "contributor_insights_enabled" {
  type        = bool
  default     = false
  description = "CloudWatch Contributor Insights on the table and its indexes (DDB-07; prod only)"
}
