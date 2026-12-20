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

variable "routes" {
  type        = map(object({ method = string, path = string, invoke_arn = string, function_name = string, validate_body = optional(bool, false) }))
  description = "Routes by key, rendered under every base path."

  validation {
    condition     = length(var.routes) > 0
    error_message = "routes must not be empty."
  }
}

variable "base_paths" {
  type        = list(string)
  description = "Base paths under which every route is exposed."

  validation {
    condition     = length(var.base_paths) > 0
    error_message = "base_paths must not be empty."
  }
}

variable "authorizer_name" {
  type        = string
  description = "Name of the user pool authorizer."

  validation {
    condition     = length(var.authorizer_name) > 0
    error_message = "authorizer_name must not be empty."
  }
}

variable "cognito_user_pool_id" {
  type        = string
  description = "Id of the user pool whose ID tokens the API accepts."

  validation {
    condition     = length(var.cognito_user_pool_id) > 0
    error_message = "cognito_user_pool_id must not be empty."
  }
}

variable "validator_name" {
  type        = string
  description = "Name of the request validator."

  validation {
    condition     = length(var.validator_name) > 0
    error_message = "validator_name must not be empty."
  }
}

variable "model" {
  type        = object({ name = string, schema = string })
  description = "Request model: name and JSON schema text."

  validation {
    condition     = length(var.model.name) > 0
    error_message = "model.name must not be empty."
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

variable "throttling" {
  type        = object({ rate_limit = number, burst_limit = number })
  description = "Stage throttling."

  validation {
    condition     = var.throttling.rate_limit >= 1
    error_message = "rate_limit must be at least 1."
  }
}

variable "enable_xray" {
  type        = bool
  description = "Active tracing of the stage; required outside the disposable profile."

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

variable "domain_name" {
  type        = string
  description = "Custom domain name of the API; never empty."

  validation {
    condition     = length(var.domain_name) > 0
    error_message = "domain_name must not be empty."
  }
}

variable "certificate_ssm_name" {
  type        = string
  description = "Name of the SSM parameter that holds the regional certificate ARN."

  validation {
    condition     = length(var.certificate_ssm_name) > 0
    error_message = "certificate_ssm_name must not be empty."
  }
}

variable "web_acl_arn" {
  type        = string
  description = "Web ACL to associate with the stage; empty for none and always empty in the disposable profile."
  default     = ""

  validation {
    condition     = var.protection_profile != "disposable" || var.web_acl_arn == ""
    error_message = "web_acl_arn must be empty in the disposable profile."
  }
}

variable "alarm_topic_arn" {
  type        = string
  description = "ARN of the topic notified by the API alarms."

  validation {
    condition     = can(regex("^arn:aws[a-z-]*:sns:[a-z0-9-]*:[0-9]{12}:.+$", var.alarm_topic_arn))
    error_message = "alarm_topic_arn must be an ARN of the sns service."
  }
}

variable "client_error_alarm" {
  type        = object({ threshold = number, period_seconds = number, description = string })
  description = "Alarm on 4XX responses; created outside the disposable profile only."
  default     = null

  validation {
    condition     = var.client_error_alarm == null ? true : (var.client_error_alarm.threshold >= 0 && var.client_error_alarm.period_seconds >= 60)
    error_message = "client_error_alarm needs a threshold of 0 or more and a period of 60 seconds or more."
  }
}

variable "published_parameters" {
  type        = map(object({ description = string, attribute = string }))
  description = "SSM parameters published from the custom domain."
  default     = {}

  validation {
    condition     = alltrue([for k, p in var.published_parameters : can(regex("^/[A-Za-z0-9_./-]+$", k)) && contains(["dns_name", "hosted_zone_id"], p.attribute)])
    error_message = "published_parameters keys must be SSM names and attribute dns_name or hosted_zone_id."
  }
}
