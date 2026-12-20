# data component

History table with its alarms.

Counterpart of the `DataStack` nested stack of the CloudFormation template. One Terragrunt unit per environment
runs this component; every workload value arrives as a typed, validated input from `_envcommon/data.hcl`.

Tests: `terraform test` with a mocked provider (`tests/`, no credentials).

## Inputs

`context`, `region_code`, `env_type`, `protection_profile`, `kms_key_arn`, `alarm_topic_arn`, `table_descriptor`, `hash_key`, `attributes`, `global_secondary_indexes`, `point_in_time_recovery`, `deletion_protection`, `contributor_insights`.

## Outputs

`table_name`, `table_arn`, `index_arns`.

## Example

```hcl
terraform {
  source = "${get_repo_root()}/aws/terraform//modules/components/data"
}
```
