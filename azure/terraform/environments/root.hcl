# Root Terragrunt configuration for Azure deployments.
# Encapsulates subscription, resource group naming, Azure backend remote state, and provider generation.

locals {
  repo_root   = get_repo_root()
  env_vars    = read_terragrunt_config(find_in_parent_folders("env.hcl"))
  region_vars = try(read_terragrunt_config(find_in_parent_folders("region.hcl")), { locals = { azure_region = "eastus" } })

  env          = local.env_vars.locals.env
  azure_region = local.region_vars.locals.azure_region
  context      = "oecalc"

  # Cloud Adoption Framework (CAF) resource group naming: rg-<context>-<region>-<env>
  resource_group_name = "rg-${local.context}-${local.azure_region}-${local.env}"
}

# Azure Blob Storage remote backend configuration
remote_state {
  backend = "azurerm"
  config = {
    resource_group_name  = "rg-terraform-state-${local.env}"
    storage_account_name = "st${local.context}tfstate${local.env}"
    container_name       = "tfstate"
    key                  = "over-engineered-simple-calculator-azure/${path_relative_to_include()}/terraform.tfstate"
  }
  generate = {
    path      = "backend.tf"
    if_exists = "overwrite_terragrunt"
  }
}

# Provider generation for azurerm
generate "provider" {
  path      = "provider.tf"
  if_exists = "overwrite_terragrunt"
  contents  = <<EOF
terraform {
  required_version = ">= 1.10.0"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
  }
}

provider "azurerm" {
  features {}
}
EOF
}

# Global inputs shared across all Azure units
inputs = {
  env                 = local.env
  azure_region        = local.azure_region
  resource_group_name = local.resource_group_name
  context             = local.context
}
