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

variable "base_paths" {
  type        = list(string)
  default     = ["/api/sls/v1", "/api/v1"]
  description = "Path prefixes served by the API, each with every route; the first one is the consumer base URL"

  validation {
    condition     = length(var.base_paths) > 0 && length(distinct(var.base_paths)) == length(var.base_paths) && alltrue([for p in var.base_paths : startswith(p, "/") && !endswith(p, "/")])
    error_message = "base_paths must be a non-empty list of unique prefixes that start with '/' and do not end with '/'."
  }
}

variable "routes" {
  type = map(object({
    method                    = string
    path                      = string # relative to each base_paths prefix, e.g. "add"
    invoke_arn                = string # invoke_arn of the Lambda alias
    function_name             = string
    qualifier                 = optional(string, "live")
    validate_calculation_body = optional(bool, false)
  }))
  description = "API routes: key => route. The API definition (OpenAPI) is generated from this map"
}

variable "stage_name" {
  type        = string
  description = "Stage name (one stage per environment)"
}

variable "cors_allow_origin" {
  type        = string
  default     = "*"
  description = "Allowed origin for CORS (the frontend domain outside dev)"
}

variable "enable_xray" {
  type        = bool
  default     = false
  description = "Enable X-Ray tracing on the stage (per environment)"
}

variable "throttling_rate_limit" {
  type        = number
  default     = 50
  description = "Steady-state requests per second for the stage"
}

variable "throttling_burst_limit" {
  type        = number
  default     = 100
  description = "Burst requests for the stage"
}

variable "log_retention_days" {
  type        = number
  default     = 14
  description = "Retention for the access logs"
}

variable "kms_key_arn" {
  type        = string
  description = "KMS key used to encrypt the access logs"
}

variable "alarm_topic_arn" {
  type        = string
  description = "SNS topic for the 5XX alarm"
}

variable "manage_account_cloudwatch_role" {
  type        = bool
  default     = true
  description = "Create the account/region-wide API Gateway CloudWatch role (only ONE stack per account/region; every environment has its own account)"
}

variable "cognito_user_pool_id" {
  type        = string
  description = "ID of the Cognito user pool (created elsewhere) whose ID tokens the API accepts, e.g. us-east-2_AbCdEf123 (GitHub environment variable COGNITO_USER_POOL_ID)"

  validation {
    condition     = can(regex("^[a-z]{2}(-[a-z]+)+-[0-9]_[0-9A-Za-z]+$", var.cognito_user_pool_id))
    error_message = "COGNITO_USER_POOL_ID is empty or malformed: expected <region>_<alphanumeric>, e.g. us-east-2_AbCdEf123. Set the variable in the GitHub environment."
  }

  validation {
    condition     = can(regex("^[a-z]{2}(-[a-z]+)+-[0-9]_[0-9A-Za-z]+$", var.cognito_user_pool_id)) ? split("_", var.cognito_user_pool_id)[0] == data.aws_region.current.region : true
    error_message = "COGNITO_USER_POOL_ID belongs to another region: the pool must be in the deployment region."
  }
}

variable "custom_domain" {
  type = object({
    domain_name = string
    zone_id     = string
  })
  default     = null
  description = "Custom domain of the API and the Route 53 hosted zone (same account) where its records go; null = execute-api endpoint only"

  validation {
    condition     = var.custom_domain == null || try(length(var.custom_domain.zone_id) > 0, false)
    error_message = "custom_domain.zone_id is required when a custom domain is set (GitHub environment variable ROUTE53_ZONE_ID)."
  }
}

variable "enable_waf" {
  type        = bool
  default     = false
  description = "Associate a WAF web ACL with the stage (on in prod)"
}

variable "waf_rate_limit_per_5min" {
  type        = number
  default     = 1000
  description = "Requests allowed per client IP in any 5-minute window before WAF blocks it"

  validation {
    condition     = var.waf_rate_limit_per_5min >= 10
    error_message = "waf_rate_limit_per_5min must be at least 10 (WAF minimum)."
  }
}
