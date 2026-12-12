# ADR 0004: Two IaC implementations selected by IAC_TOOL

Status: Superseded by [ADR 0005](0005-cloudformation-only-root-and-nested-stacks.md)

## Context

The AWS backend is described twice: as Terraform modules deployed per environment with Terragrunt (`aws/terraform/modules/`, `aws/terraform/environments/`) and as an AWS SAM / CloudFormation template (`aws/cloudformation/template.yaml`, `samconfig.toml`, `parameters/`). [ADR 0003](0003-multi-cloud-isolated-roots-and-multi-region-ready.md) introduced the CloudFormation twin so that the native AWS deployment option can be evaluated against Terraform.

Both implementations describe the same resources and keep the same external contracts (API paths, response shape, SSM parameters). They are mutually exclusive per environment (ADR 0003).

## Decision

- The repository keeps both implementations.
- The GitHub environment variable `IAC_TOOL` (`terraform` or `cloudformation`) selects the engine of each environment. `.github/workflows/deploy.yml` stops before any AWS call when the variable is missing or has another value.
- When `IAC_TOOL` is `terraform`, the workflow sets up Terraform and Terragrunt (`.github/actions/setup-iac`) and runs `terragrunt run --all plan` and `apply` in `aws/terraform/environments/<env>/us-east-2`.
- When `IAC_TOOL` is `cloudformation`, the workflow runs `sam build` and `sam deploy --config-env <env>` in `aws/cloudformation`.
- The smoke test runs for both engines and reads the API base URL from the Terragrunt outputs or from the CloudFormation stack outputs, respectively.
- The `iac` job of `.github/workflows/aws-ci.yml` checks both implementations on every change under `aws/**` (Terraform and Terragrunt formatting, `sam validate --lint`).

## Consequences

- An environment is deployed by one engine at a time, as selected by `IAC_TOOL`.
- `.github/workflows/destroy-dev.yml` uses Terragrunt (`terragrunt run --all -- destroy`).
- An infrastructure change is made in both implementations, which doubles the review effort.
- Tooling versions of both paths (Terraform, Terragrunt, SAM) are maintained in the workflows.
