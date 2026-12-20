# eventbridge-rule

Event rule with one target, a retry policy and a dead-letter queue.

Tests: `terraform test` with a mocked provider (`tests/`, no credentials).

## Inputs

`context`, `region_code`, `env_type`, `name_descriptor`, `description`, `bus_name`, `event_pattern`, `target`.

## Outputs

`rule_name`, `rule_arn`, `effective_settings` (settings in use, read by the component tests).

## Example

```hcl
module "eventbridge_rule" {
  source = "../../blocks/eventbridge-rule"

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type
  # ... block inputs
}
```
