variable "protection_profile" {
  type        = string
  description = "Profile"

  validation {
    condition     = var.protection_profile == "strict" ? true : false
    error_message = "Not strict."
  }
}

locals {
  relaxed = "strict" != var.protection_profile
}
