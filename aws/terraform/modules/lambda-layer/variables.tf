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

variable "layers" {
  type = map(object({
    source_dir  = string
    description = optional(string, "")
  }))
  description = "Layers to publish. Each source_dir must contain python/ (built by scripts/build_layer.py)"
}

variable "compatible_runtimes" {
  type        = list(string)
  description = "Lambda runtimes the layers are built for"
  default     = ["python3.14"]
}

variable "compatible_architectures" {
  type        = list(string)
  description = "Instruction set architectures the layers are built for"
  default     = ["arm64"]
}
