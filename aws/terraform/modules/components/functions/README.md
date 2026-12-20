# functions component

Dependencies layer and the functions, each with its own role, log group, live alias and alarms.

Counterpart of the `AppStack (functions part)` nested stack of the CloudFormation template. One Terragrunt unit per environment
runs this component; every workload value arrives as a typed, validated input from `_envcommon/functions.hcl`.

Status: implemented; `terraform test` (`tests/functions.tftest.hcl`) covers the wiring of rows L1, F1, F2, F4-F6, R1, R2, G1 and the `CONFIG_DIGEST` expression, whose fixture value comes from `cfn_build.compute_digest`.

## Inputs

`context`, `region_code`, `env_type`, `protection_profile`, `permissions_boundary_name`, `alarm_topic_arn`, `enable_xray`, `log_retention_days`, `cors_allow_origin`, `cognito_user_pool_id`, `cognito_app_client_id`, `artifact_bucket`, `layer_artifact`, `layer_description`, `common_environment`, `functions`.

## Outputs

`layer_version_arn`, `functions`, `config_digest`, `effective_settings`.

## Example

```hcl
terraform {
  source = "${get_repo_root()}/aws/terraform//modules/components/functions"
}
```
