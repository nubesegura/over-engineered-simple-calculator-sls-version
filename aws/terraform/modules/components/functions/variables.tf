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

variable "permissions_boundary_name" {
  type        = string
  description = "Name of the permissions boundary policy that every role carries."

  validation {
    condition     = can(regex("^iamp-[a-z0-9]+-baseline-boundary-org$", var.permissions_boundary_name))
    error_message = "permissions_boundary_name must look like iamp-<region code>-baseline-boundary-org."
  }
}

variable "alarm_topic_arn" {
  type        = string
  description = "ARN of the topic notified by the function alarms."

  validation {
    condition     = can(regex("^arn:aws[a-z-]*:sns:[a-z0-9-]*:[0-9]{12}:.+$", var.alarm_topic_arn))
    error_message = "alarm_topic_arn must be an ARN of the sns service."
  }
}

variable "enable_xray" {
  type        = bool
  description = "Active tracing of the functions; required outside the disposable profile."

  validation {
    condition     = var.protection_profile == "disposable" || var.enable_xray
    error_message = "enable_xray must be true unless the profile is disposable."
  }
}

variable "log_retention_days" {
  type        = number
  description = "Retention of the log groups in days; at least 90 outside the disposable profile."

  validation {
    condition     = contains([1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365, 400, 545, 731, 1096, 1827, 2192, 2557, 2922, 3288, 3653], var.log_retention_days)
    error_message = "log_retention_days must be a retention value that CloudWatch Logs accepts."
  }

  validation {
    condition     = var.protection_profile == "disposable" || var.log_retention_days >= 90
    error_message = "log_retention_days must be at least 90 unless the profile is disposable."
  }
}

variable "cors_allow_origin" {
  type        = string
  description = "Allowed origin; never the wildcard outside the disposable profile."

  validation {
    condition     = length(var.cors_allow_origin) > 0
    error_message = "cors_allow_origin must not be empty."
  }

  validation {
    condition     = var.protection_profile == "disposable" || var.cors_allow_origin != "*"
    error_message = "cors_allow_origin must not be the wildcard unless the profile is disposable."
  }
}

variable "cognito_user_pool_id" {
  type        = string
  description = "Id of the Cognito user pool that authorizes the API (not a secret); only shapes the configuration digest."

  validation {
    condition     = can(regex("^[A-Za-z0-9_-]+$", var.cognito_user_pool_id))
    error_message = "cognito_user_pool_id must be a user pool id."
  }
}

variable "cognito_app_client_id" {
  type        = string
  description = "App client id of the user pool, audience of the ID token (not a secret)."

  validation {
    condition     = can(regex("^[A-Za-z0-9]+$", var.cognito_app_client_id))
    error_message = "cognito_app_client_id must be an app client id."
  }
}

variable "artifact_bucket" {
  type        = string
  description = "Bucket that holds the packages (owned by the account baseline)."

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$", var.artifact_bucket))
    error_message = "artifact_bucket must be a bucket name."
  }
}

variable "layer_artifact" {
  type        = object({ key = string, sha256_b64 = string })
  description = "Key and base64 SHA-256 of the dependencies layer package."

  validation {
    condition     = length(var.layer_artifact.key) > 0 && can(regex("^[A-Za-z0-9+/]{43}=$", var.layer_artifact.sha256_b64))
    error_message = "layer_artifact needs a key and a base64 SHA-256."
  }
}

variable "layer_description" {
  type        = string
  description = "Description of the layer."

  validation {
    condition     = length(var.layer_description) <= 256
    error_message = "layer_description must have at most 256 characters."
  }
}

variable "common_environment" {
  type        = map(string)
  description = "Environment variables shared by every function and not derived from other inputs (names and ids only)."
  default     = {}

  validation {
    condition     = alltrue([for k in keys(var.common_environment) : can(regex("^[A-Z][A-Z0-9_]*$", k))])
    error_message = "environment names must be upper case letters, digits and underscores."
  }
}

variable "functions" {
  type = map(object({
    handler     = optional(string, "handler.handler")
    memory_mb   = optional(number, 256)
    timeout_s   = number
    environment = optional(map(string), {})
    statements  = optional(list(object({ sid = string, actions = list(string), resources = list(string), condition = optional(map(map(list(string))), {}) })), [])
    artifact    = object({ key = string, sha256_b64 = string })
    sqs_source  = optional(object({ queue_arn = string, batch_size = number, maximum_concurrency = number, maximum_batching_window_s = number }))
  }))
  description = "Functions by service name."

  validation {
    condition     = length(var.functions) > 0
    error_message = "functions must not be empty."
  }

  validation {
    condition     = alltrue([for k in keys(var.functions) : can(regex("^[a-z][a-z0-9-]{1,30}$", k))])
    error_message = "function keys must be lowercase kebab-case names."
  }
}
