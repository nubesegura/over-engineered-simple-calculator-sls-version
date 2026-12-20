variable "no_type" {
  description = "Missing type."

  validation {
    condition     = true
    error_message = "x"
  }
}

variable "no_description" {
  type = string

  validation {
    condition     = true
    error_message = "x"
  }
}

variable "no_validation" {
  type        = string
  description = "Missing validation."
}

variable "flag" {
  type        = bool
  description = "A bool may go without validation."
}

variable "empty" {
}
