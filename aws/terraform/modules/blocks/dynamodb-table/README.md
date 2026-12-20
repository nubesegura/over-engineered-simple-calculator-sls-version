# dynamodb-table

On-demand table with a customer managed key, optional Contributor Insights and throttle alarms.

Tests: `terraform test` with a mocked provider (`tests/`, no credentials).

## Inputs

`context`, `region_code`, `env_type`, `descriptor`, `hash_key`, `attributes`, `global_secondary_indexes`, `kms_key_arn`, `point_in_time_recovery`, `deletion_protection`, `contributor_insights`, `alarm_topic_arn`.

## Outputs

`table_name`, `table_arn`, `index_arns`, `effective_settings` (settings in use, read by the component tests).

## Example

```hcl
module "dynamodb_table" {
  source = "../../blocks/dynamodb-table"

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type
  # ... block inputs
}
```
