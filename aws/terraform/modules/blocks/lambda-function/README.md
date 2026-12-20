# lambda-function

Function with its own role (boundary, inline policy only), log group, live alias, optional queue mapping and alarms.

Status: implemented; `terraform test` covers rows F1, F4-F6, R1, R2 and G1 (`tests/lambda_function.tftest.hcl`). The role has one inline policy and no managed policy; the code is a reference to a stored object. `memory_mb`, `runtime` and `architecture` have no default.

## Inputs

`context`, `region_code`, `env_type`, `service`, `runtime`, `architecture`, `handler`, `memory_mb`, `timeout_s`, `environment`, `statements`, `layers`, `tracing`, `log_retention_days`, `permissions_boundary_name`, `artifact`, `sqs_source`, `alarm_topic_arn`.

## Outputs

`function_name`, `alias_arn`, `alias_invoke_arn`, `role_arn`, `log_group_arn`, `effective_settings`.

## Example

```hcl
module "lambda_function" {
  source = "../../blocks/lambda-function"

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type
  # ... block inputs
}
```
