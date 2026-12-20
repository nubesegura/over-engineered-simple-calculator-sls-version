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

variable "descriptor" {
  type        = string
  description = "Kebab-case descriptor that identifies the resource inside the workload (naming segment)."

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{0,31}(-[a-z0-9]{1,32})*$", var.descriptor))
    error_message = "descriptor must be lowercase kebab-case."
  }
}

variable "description" {
  type        = string
  description = "Layer description."

  validation {
    condition     = length(var.description) <= 256
    error_message = "description must have at most 256 characters."
  }
}

variable "artifact" {
  type        = object({ bucket = string, key = string, sha256_b64 = string })
  description = "S3 object that holds the layer package and its SHA-256 (base64)."

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$", var.artifact.bucket)) && length(var.artifact.key) > 0 && can(regex("^[A-Za-z0-9+/]{43}=$", var.artifact.sha256_b64))
    error_message = "artifact needs a bucket name, a key and a base64 SHA-256 (44 characters)."
  }
}

variable "runtimes" {
  type        = list(string)
  description = "Compatible runtimes."

  validation {
    condition     = length(var.runtimes) > 0
    error_message = "runtimes must not be empty."
  }
}

variable "architectures" {
  type        = list(string)
  description = "Compatible architectures."

  validation {
    condition     = length(var.architectures) > 0 && alltrue([for a in var.architectures : contains(["arm64", "x86_64"], a)])
    error_message = "architectures must be arm64 and/or x86_64."
  }
}
