# api component

REST API with its stage, logs, custom domain and alarms.

Counterpart of the `AppStack (API part)` nested stack of the CloudFormation template. One Terragrunt unit per environment
runs this component; every workload value arrives as a typed, validated input from `_envcommon/api.hcl`.

The 4XX alarm is created outside the disposable profile only; CORS wildcard, tracing and log retention follow the
protection profile rules in `variables.tf`. Tests: `terraform test` in this folder (mock provider, no credentials).

## Inputs

`context`, `region_code`, `env_type`, `protection_profile`, `routes`, `base_paths`, `authorizer_name`, `cognito_user_pool_id`, `validator_name`, `model`, `cors_allow_origin`, `throttling`, `enable_xray`, `log_retention_days`, `domain_name`, `certificate_ssm_name`, `web_acl_arn`, `alarm_topic_arn`, `client_error_alarm`, `published_parameters`.

## Outputs

`api_id`, `api_base_url`, `api_regional_domain_name`, `stage_name`, `effective_settings` (read by the tests).

## Example

```hcl
terraform {
  source = "${get_repo_root()}/aws/terraform//modules/components/api"
}
```
