# security component

Main customer managed key of the workload.

Counterpart of the `SecurityStack` nested stack of the CloudFormation template. One Terragrunt unit per environment
runs this component; every workload value arrives as a typed, validated input from `_envcommon/security.hcl`.

Tests: `terraform test` with a mocked provider (`tests/`, no credentials).

## Inputs

`context`, `region_code`, `env_type`, `protection_profile`, `kms_deletion_window_days`.

## Outputs

`kms_key_arn`, `kms_key_id`, `kms_alias_name`.

## Example

```hcl
terraform {
  source = "${get_repo_root()}/aws/terraform//modules/components/security"
}
```
