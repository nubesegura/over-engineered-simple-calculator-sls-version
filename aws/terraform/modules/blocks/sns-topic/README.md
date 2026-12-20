# sns-topic

Encrypted topic with a policy (rule publishers, alarms of this account, TLS only) and an optional e-mail subscription.

Tests: `terraform test` with a mocked provider (`tests/`, no credentials).

## Inputs

`context`, `region_code`, `env_type`, `descriptor`, `kms_key_id`, `publisher_rule_arns`, `allow_cloudwatch_alarms`, `email_endpoint` (sensitive, nullable).

## Outputs

`topic_name`, `topic_arn`, `effective_settings` (settings in use, read by the component tests).

## Example

```hcl
module "sns_topic" {
  source = "../../blocks/sns-topic"

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type
  # ... block inputs
}
```
