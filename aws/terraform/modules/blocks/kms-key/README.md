# kms-key

Customer managed key and its alias (rotation on, policy with the four standard statements).

Tests: `terraform test` with a mocked provider (`tests/`, no credentials).

## Inputs

`context`, `region_code`, `env_type`, `deletion_window_days` (7-30), `via_services`, `service_producers`, `description`.

## Outputs

`alias_name`, `key_id`, `key_arn`, `effective_settings` (settings in use, read by the component tests).

## Example

```hcl
module "kms_key" {
  source = "../../blocks/kms-key"

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type
  # ... block inputs
}
```
