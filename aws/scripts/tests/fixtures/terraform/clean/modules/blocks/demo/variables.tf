variable "context" {
  type        = string
  description = "Naming segment."

  validation {
    condition     = can(regex("^[a-z]+$", var.context))
    error_message = "context must be lowercase letters."
  }
}
