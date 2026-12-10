# AWS Terragrunt Environments & Multi-Region Guide

This directory manages multi-environment, multi-region deployments for the AWS serverless calculator backend using Terragrunt.

## Structure Overview

```
aws/terraform/environments/
├── root.hcl                          # Global Terragrunt root: provider, remote state, naming inputs
├── common/                           # DRY unit configurations shared by all environments and regions
├── README.md                         # This guide
├── dev/
│   ├── env.hcl                       # Environment-level settings (dev account, tags, alert email)
│   ├── _global/                      # Account-wide resources (IAM roles, global Route 53)
│   └── us-east-2/                    # Primary active region
│       ├── region.hcl                # Regional settings: locals { aws_region = "us-east-2" }
│       ├── platform/                 # Foundational units (data, messaging, security, sqs-history)
│       ├── services/                 # Application compute units (calc-*, history-*, layers)
│       └── edge/                     # API entrypoint (api)
└── prod/                             # Production environment (identical structure, prod account)
```

## How Multi-Region Works

1. **State Isolation per Region:**
   The remote S3 state key is automatically computed relative to `root.hcl`:
   `over-engineered-simple-calculator-sls-version/<env>/<region>/<group>/<unit>/terraform.tfstate`
   Each region and unit maintains its own isolated `.tfstate` file, ensuring that a regional outage never impacts another region's management.

2. **Regional Parameter Inheritance (`region.hcl`):**
   Units automatically search for `region.hcl` in parent directories via `find_in_parent_folders("region.hcl")`. The active region name is passed to AWS provider generation and naming tags without hardcoding.

## How to Add a New AWS Region

To add a secondary region (e.g., `us-west-2` for disaster recovery or latency optimization) to an environment:

1. **Create the Regional Directory:**
   ```bash
   mkdir -p aws/terraform/environments/<env>/us-west-2
   ```

2. **Create `region.hcl`:**
   Create `aws/terraform/environments/<env>/us-west-2/region.hcl` with:
   ```hcl
   locals {
     aws_region = "us-west-2"
   }
   ```

3. **Instantiate Regional Units:**
   Copy or symlink the required unit folders (`platform/`, `services/`, `edge/`) from `us-east-2/` into `us-west-2/`.
   Each unit's `terragrunt.hcl` simply includes `root.hcl` and `common/<unit>.hcl`:
   ```hcl
   include "root" {
     path = find_in_parent_folders("root.hcl")
   }

   include "envcommon" {
     path = "${dirname(find_in_parent_folders("root.hcl"))}/common/<unit>.hcl"
   }
   ```

4. **Validate and Deploy:**
   Run Terragrunt commands targeting only the new regional directory:
   ```bash
   cd aws/terraform/environments/<env>/us-west-2
   terragrunt run --all validate
   ```
