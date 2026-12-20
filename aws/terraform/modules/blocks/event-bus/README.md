# event-bus

Custom event bus with an account-only put policy and an archive.

Tests: `terraform test` with a mocked provider (`tests/`, no credentials).

## Inputs

`context`, `region_code`, `env_type`, `archive_retention_days`.

## Outputs

`bus_name`, `bus_arn`, `archive_name`.

## Example

```hcl
module "event_bus" {
  source = "../../blocks/event-bus"

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type
  # ... block inputs
}
```
