# Azure Multi-Region & Environment Terragrunt Structure

This directory organizes the Azure infrastructure deployments for the Over-Engineered Simple Calculator.

## Hierarchy

```
azure/terraform/environments/
├── root.hcl               # Root configuration (provider azurerm, backend state in Azure Blob Storage)
├── README.md              # Regional deployment guide
├── dev/
│   ├── env.hcl            # Environment-level configuration
│   ├── _global/           # Subscription-wide global resources (Front Door, Global DNS, RBAC)
│   └── eastus/            # Active primary region (East US)
│       └── region.hcl     # locals { azure_region = "eastus" }
└── prod/
    ├── env.hcl            # Environment-level configuration
    ├── _global/           # Subscription-wide global resources
    └── eastus/            # Active primary region (East US)
        └── region.hcl     # locals { azure_region = "eastus" }
```

## Adding a New Azure Region

To add a secondary Azure region (e.g. `westeurope`):

1. Create directory `<env>/<region>/` (e.g., `dev/westeurope/`).
2. Add `region.hcl` defining:
   ```hcl
   locals {
     azure_region = "westeurope"
   }
   ```
3. Instantiate regional service units referencing `azure/terraform/modules/`.
4. Run `terragrunt run --all plan` inside `<env>/<region>/`.
