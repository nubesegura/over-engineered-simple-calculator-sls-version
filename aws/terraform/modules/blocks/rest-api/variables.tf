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

variable "routes" {
  type        = map(object({ method = string, path = string, invoke_arn = string, function_name = string, validate_body = optional(bool, false) }))
  description = "Routes by key; the block renders them under every base path."

  validation {
    condition     = length(var.routes) > 0
    error_message = "routes must not be empty."
  }

  validation {
    condition     = alltrue([for r in values(var.routes) : contains(["GET", "POST", "PUT", "PATCH", "DELETE"], r.method) && can(regex("^[a-z0-9-]+$", r.path)) && can(regex("^arn:aws[a-z-]*:apigateway:[a-z0-9-]*:lambda:path/.+$", r.invoke_arn))])
    error_message = "each route needs a method, a path segment and a Lambda invoke ARN."
  }
}

variable "base_paths" {
  type        = list(string)
  description = "Base paths under which every route is exposed."

  validation {
    condition     = length(var.base_paths) > 0 && alltrue([for p in var.base_paths : can(regex("^(/[a-z0-9-]+)*$", p))])
    error_message = "base_paths must be non-empty, each one empty or made of lowercase path segments."
  }
}

variable "authorizer_name" {
  type        = string
  description = "Name of the user pool authorizer."

  validation {
    condition     = can(regex("^[A-Za-z0-9-]{1,64}$", var.authorizer_name))
    error_message = "authorizer_name must be 1 to 64 letters, digits or dashes."
  }
}

variable "cognito_user_pool_id" {
  type        = string
  description = "Id of the user pool whose ID tokens the API accepts."

  validation {
    condition     = can(regex("^[a-z]{2}(-[a-z]+)+-[0-9]_[A-Za-z0-9]+$", var.cognito_user_pool_id))
    error_message = "cognito_user_pool_id must look like <Region>_<id>."
  }
}

variable "validator_name" {
  type        = string
  description = "Name of the request validator."

  validation {
    condition     = can(regex("^[A-Za-z0-9-]{1,64}$", var.validator_name))
    error_message = "validator_name must be 1 to 64 letters, digits or dashes."
  }
}

variable "model" {
  type        = object({ name = string, schema = string })
  description = "Request model: name and JSON schema text."

  validation {
    condition     = can(regex("^[A-Za-z0-9]{1,64}$", var.model.name)) && can(jsondecode(var.model.schema))
    error_message = "model needs an alphanumeric name and a JSON schema."
  }
}

variable "cors_allow_origin" {
  type        = string
  description = "Value of the allowed origin header."

  validation {
    condition     = length(var.cors_allow_origin) > 0
    error_message = "cors_allow_origin must not be empty."
  }
}

variable "throttling" {
  type        = object({ rate_limit = number, burst_limit = number })
  description = "Stage throttling."

  validation {
    condition     = var.throttling.rate_limit >= 1 && var.throttling.burst_limit >= var.throttling.rate_limit
    error_message = "rate_limit must be at least 1 and burst_limit at least rate_limit."
  }
}

variable "tracing" {
  type        = bool
  description = "Active tracing of the stage."
}

variable "log_retention_days" {
  type        = number
  description = "Retention of the log groups in days."

  validation {
    condition     = contains([1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365, 400, 545, 731, 1096, 1827, 2192, 2557, 2922, 3288, 3653], var.log_retention_days)
    error_message = "log_retention_days must be a retention value that CloudWatch Logs accepts."
  }
}

variable "domain_name" {
  type        = string
  description = "Custom domain name of the API."

  validation {
    condition     = can(regex("^([a-z0-9-]+[.])+[a-z]{2,}$", var.domain_name))
    error_message = "domain_name must be a valid host name and must not be empty."
  }
}

variable "certificate_ssm_name" {
  type        = string
  description = "Name of the SSM parameter that holds the regional certificate ARN."

  validation {
    condition     = can(regex("^/[A-Za-z0-9_./-]+$", var.certificate_ssm_name))
    error_message = "certificate_ssm_name must be an SSM parameter name."
  }
}

variable "web_acl_arn" {
  type        = string
  description = "Web ACL to associate with the stage; empty for none."
  default     = ""

  validation {
    condition     = var.web_acl_arn == "" || can(regex("^arn:aws[a-z-]*:wafv2:[a-z0-9-]*:[0-9]{12}:regional/webacl/.+$", var.web_acl_arn))
    error_message = "web_acl_arn must be empty or a regional web ACL ARN."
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
  description = "Alarm on 4XX responses; null for none."
  default     = null

  validation {
    condition     = var.client_error_alarm == null ? true : (var.client_error_alarm.threshold >= 0 && var.client_error_alarm.period_seconds >= 60)
    error_message = "client_error_alarm needs a threshold of 0 or more and a period of 60 seconds or more."
  }
}

variable "published_parameters" {
  type        = map(object({ description = string, attribute = string }))
  description = "SSM parameters published from the custom domain: name to description and attribute (dns_name or hosted_zone_id)."
  default     = {}

  validation {
    condition     = alltrue([for k, p in var.published_parameters : can(regex("^/[A-Za-z0-9_./-]+$", k)) && contains(["dns_name", "hosted_zone_id"], p.attribute)])
    error_message = "published_parameters keys must be SSM names and attribute dns_name or hosted_zone_id."
  }
}
