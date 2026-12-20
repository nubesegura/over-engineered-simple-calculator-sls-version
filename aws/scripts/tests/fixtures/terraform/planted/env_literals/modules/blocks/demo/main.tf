locals {
  is_prod = var.env_type == "prod"
  retain  = var.env_type == "dev" ? 7 : 90
}
