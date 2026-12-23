# AWS Terragrunt Environments & Multi-Region Guide

This directory manages multi-environment, multi-region deployments for the AWS serverless calculator backend using Terragrunt.

## Structure Overview

```
aws/terraform/environments/
├── root.hcl                          # Terragrunt root: backend, provider, protection profile
├── naming.hcl                        # Workload context used in names
├── _envcommon/                       # One file per unit, shared by every environment: security, messaging, data, functions, api
├── README.md                         # This guide
├── dev/
│   ├── env.hcl                       # Every value that differs per environment (see below)
│   └── us-east-2/                    # Primary active region
│       ├── region.hcl                # Regional settings: locals { aws_region = "us-east-2" }
│       ├── platform/{security,messaging,data}/
│       ├── services/functions/
│       └── edge/api/
└── prod/                             # Same five units, prod account
```

## Shared blocks

The five components are in `aws/terraform/modules/components`. The blocks they call are not in this repository: each
`source` points to `blocks/<name>` of the public repository `nubesegura/nubesegura-terraform-modules` at a release tag
(`?ref=vX.Y.Z`); their code, tests and custom rules scan live there. `terraform init` downloads them from GitHub.

To raise the release: change `?ref=` in the components, add the line `<tag> <commit SHA of the tag>` to
`aws/terraform/block-pins.txt` (and remove the line of a release no longer used), run
`bash scripts/ci_local.sh terraform` and compare a plan of each dev unit before the merge. The CI step **Block source
pins** (`bash scripts/ci_local.sh terraform-pins`, `aws/scripts/block_pins.py`) fails on any other source and on a tag
that no longer points to the recorded commit.

## Environment values and runtime inputs

`env.hcl` holds exactly the CloudFormation parameter values in snake case (equal to
`aws/cloudformation/parameters/<env>-us-east-2.json` when the file was written; there is no automatic synchronization,
backlog IB-06): `log_retention_days`, `kms_deletion_window_days`, `table_point_in_time_recovery`,
`table_deletion_protection`, `table_contributor_insights`, `enable_xray`, `api_throttling_rate_limit`,
`api_throttling_burst_limit`, `cors_allow_origin`, `api_domain_name`, `event_archive_retention_days`,
`permissions_boundary_name` and `web_acl_ssm_name` (`null` in dev, `""` in prod, as in `stacks.json`; not read yet,
backlog IB-10). Plus `env`, `aws_region` and the two Cognito values below.

Runtime values are never written in a file. They are read with `get_env("<NAME>")` and **no default**, so a missing
value stops the run:

| Variable | Read in | Meaning |
|---|---|---|
| `AWS_ACCOUNT_ID` | `root.hcl` | account the provider accepts (`allowed_account_ids`) |
| `TG_STATE_BUCKET` | `root.hcl` | state bucket of the account baseline |
| `COGNITO_USER_POOL_ID`, `COGNITO_APP_CLIENT_ID` | `env.hcl` | user pool of the API authorizer |

The support e-mail is read by no HCL file; it reaches the `messaging` component only as `TF_VAR_alert_email`. Local
manual runs export these variables (there is no `secrets.yml` fallback any more).
`aws/scripts/tests/terraform/test_tf_envvalues.py` checks the names and types of `env.hcl`, the `get_env` calls, and
that no e-mail literal or placeholder account number is in the tracked files.

`apply` and `plan` of `functions` and `api` need the artifact manifest `aws/.build/terraform/artifacts-<env>.json` from
`aws/scripts/tf_package.py`: no manifest, a manifest of another environment or one without exactly the seven expected
packages fails by design. `TG_DESTROY=true` (placeholder packages) is accepted only by `plan -destroy` and `apply <saved plan file>`;
a bare `destroy`, an `apply` without a plan file and a plan that is not a destroy plan are refused.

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
   Each unit's `terragrunt.hcl` simply includes `root.hcl` and `_envcommon/<unit>.hcl`:
   ```hcl
   include "root" {
     path = find_in_parent_folders("root.hcl")
   }

   include "envcommon" {
     path = "${dirname(find_in_parent_folders("root.hcl"))}/_envcommon/<unit>.hcl"
   }
   ```

4. **Validate and Deploy:**
   Run Terragrunt commands targeting only the new regional directory:
   ```bash
   cd aws/terraform/environments/<env>/us-west-2
   terragrunt run --all validate
   ```
