# sqs-queue

Encrypted queue with a policy (rule senders, TLS only), optional redrive and an optional not-empty alarm.

Tests: `terraform test` with a mocked provider (`tests/`, no credentials).

## Inputs

`context`, `region_code`, `env_type`, `descriptor`, `kms_key_id`, `visibility_timeout`, `retention_seconds`, `redrive`, `allow_rules`, `alarm`.

## Outputs

`queue_name`, `queue_arn`, `queue_url`, `effective_settings` (settings in use, read by the component tests).

## Example

```hcl
module "sqs_queue" {
  source = "../../blocks/sqs-queue"

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type
  # ... block inputs
}
```
