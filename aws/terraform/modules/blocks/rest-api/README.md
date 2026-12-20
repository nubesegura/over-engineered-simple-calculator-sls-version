# rest-api

REST API built from a generated OpenAPI body, stage, logs, custom domain, optional web ACL association and alarms.

Creates the REST API (regional, execute-api endpoint always disabled, no description), its stage, access and execution
log groups, custom domain with the root mapping, optional web ACL association (`web_acl_arn`), one invoke permission per
route and base path on the `live` alias, the 5XX alarm, the optional 4XX alarm (`client_error_alarm`) and the optional
published SSM parameters. The OpenAPI 3.0 body is generated from `routes` x `base_paths`: every method route has an
`OPTIONS` preflight without authorizer. The execution log group is created before the stage. No hosted zone is read or
written: the shared resources own the DNS records.

Tests: `terraform test` in this folder (mock provider, no credentials).

## Inputs

`context`, `region_code`, `env_type`, `routes`, `base_paths`, `authorizer_name`, `cognito_user_pool_id`, `validator_name`, `model`, `cors_allow_origin`, `throttling`, `tracing`, `log_retention_days`, `domain_name`, `certificate_ssm_name`, `web_acl_arn`, `alarm_topic_arn`, `client_error_alarm`, `published_parameters`.

## Outputs

`api_id`, `api_base_url` (`https://<domain>`), `api_regional_domain_name`, `stage_name`, `effective_settings` (read by the tests).

## Example

```hcl
module "rest_api" {
  source = "../../blocks/rest-api"

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type
  # ... block inputs
}
```
