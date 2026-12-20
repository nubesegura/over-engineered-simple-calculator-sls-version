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

variable "service" {
  type        = string
  description = "Kebab-case descriptor that identifies the resource inside the workload (naming segment)."

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{0,31}(-[a-z0-9]{1,32})*$", var.service))
    error_message = "service must be lowercase kebab-case."
  }
}

variable "handler" {
  type        = string
  description = "Handler of the function."
  default     = "handler.handler"

  validation {
    condition     = can(regex("^[A-Za-z0-9_.]+$", var.handler))
    error_message = "handler must be a module.function path."
  }
}

variable "memory_mb" {
  type        = number
  description = "Memory size in MB."

  validation {
    condition     = var.memory_mb >= 128 && var.memory_mb <= 10240
    error_message = "memory_mb must be from 128 to 10240."
  }
}

variable "timeout_s" {
  type        = number
  description = "Timeout in seconds."

  validation {
    condition     = var.timeout_s >= 1 && var.timeout_s <= 900
    error_message = "timeout_s must be from 1 to 900."
  }
}

variable "environment" {
  type        = map(string)
  description = "Environment variables of the function (names and ids only, no secrets)."
  default     = {}

  validation {
    condition     = alltrue([for k in keys(var.environment) : can(regex("^[A-Z][A-Z0-9_]*$", k))])
    error_message = "environment names must be upper case letters, digits and underscores."
  }
}

variable "statements" {
  type        = list(object({ sid = string, actions = list(string), resources = list(string), condition = optional(map(map(list(string))), {}) }))
  description = "Statements of the inline policy; the own-log statement and the conditional trace statement are added by the block."
  default     = []

  validation {
    condition     = alltrue([for s in var.statements : can(regex("^[A-Za-z0-9]+$", s.sid)) && length(s.actions) > 0 && length(s.resources) > 0])
    error_message = "each statement needs an alphanumeric sid, actions and resources."
  }
}

variable "layers" {
  type        = list(string)
  description = "Layer version ARNs."
  default     = []

  validation {
    condition     = alltrue([for l in var.layers : l == null || can(regex("^arn:aws[a-z-]*:lambda:[a-z0-9-]*:[0-9]{12}:layer:.+:[0-9]+$", l))])
    error_message = "layers must be layer version ARNs (null only while the layer version is not known yet)."
  }
}

variable "tracing" {
  type        = bool
  description = "Active tracing; false passes the trace header through."
}

variable "log_retention_days" {
  type        = number
  description = "Retention of the log group in days."

  validation {
    condition     = contains([1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365, 400, 545, 731, 1096, 1827, 2192, 2557, 2922, 3288, 3653], var.log_retention_days)
    error_message = "log_retention_days must be a retention value that CloudWatch Logs accepts."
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

variable "artifact" {
  type        = object({ bucket = string, key = string, sha256_b64 = string })
  description = "S3 object that holds the function package and its SHA-256 (base64)."

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$", var.artifact.bucket)) && length(var.artifact.key) > 0 && can(regex("^[A-Za-z0-9+/]{43}=$", var.artifact.sha256_b64))
    error_message = "artifact needs a bucket name, a key and a base64 SHA-256 (44 characters)."
  }
}

variable "sqs_source" {
  type        = object({ queue_arn = string, batch_size = number, maximum_concurrency = number, maximum_batching_window_s = number })
  description = "Queue that triggers the alias of the function; null for none."
  default     = null

  validation {
    condition     = var.sqs_source == null ? true : (can(regex("^arn:aws[a-z-]*:sqs:[a-z0-9-]*:[0-9]{12}:.+$", var.sqs_source.queue_arn)) && var.sqs_source.batch_size >= 1 && var.sqs_source.batch_size <= 10 && var.sqs_source.maximum_concurrency >= 2 && var.sqs_source.maximum_concurrency <= 1000 && var.sqs_source.maximum_batching_window_s >= 0 && var.sqs_source.maximum_batching_window_s <= 300)
    error_message = "sqs_source needs an SQS ARN, batch_size 1-10, maximum_concurrency 2-1000 and a batching window of 0-300 seconds."
  }
}

variable "alarm_topic_arn" {
  type        = string
  description = "ARN of the topic notified by the error and throttle alarms."

  validation {
    condition     = can(regex("^arn:aws[a-z-]*:sns:[a-z0-9-]*:[0-9]{12}:.+$", var.alarm_topic_arn))
    error_message = "alarm_topic_arn must be an ARN of the sns service."
  }
}

variable "runtime" {
  type        = string
  description = "Lambda runtime of the function."

  validation {
    condition     = can(regex("^python3\\.[0-9]{1,2}$", var.runtime))
    error_message = "runtime must be a Python runtime such as python3.14."
  }
}

variable "architecture" {
  type        = string
  description = "Instruction set architecture of the function."

  validation {
    condition     = contains(["arm64", "x86_64"], var.architecture)
    error_message = "architecture must be arm64 or x86_64."
  }
}
