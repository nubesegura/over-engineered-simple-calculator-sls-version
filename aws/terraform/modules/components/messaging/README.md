# messaging component

Event bus with archive, errors topic, history queue with its dead-letter queues, two rules and the dead-letter alarms.

Counterpart of the `MessagingStack` nested stack of the CloudFormation template. One Terragrunt unit per environment
runs this component; every workload value arrives as a typed, validated input from `_envcommon/messaging.hcl`.

Tests: `terraform test` with a mocked provider (`tests/`, no credentials).

## Inputs

`context`, `region_code`, `env_type`, `kms_key_arn`, `archive_retention_days`, `alert_email` (sensitive, no default), `calculation_event`, `internal_error_event`, `history_queue`.

## Outputs

`event_bus_name`, `event_bus_arn`, `error_topic_arn`, `history_queue_name`, `history_queue_arn`.

## Example

```hcl
terraform {
  source = "${get_repo_root()}/aws/terraform//modules/components/messaging"
}
```
