# Architecture

Serverless backend of the calculator, one of several interchangeable backends behind the same API host name (traffic weights live in the shared-resources repository): API Gateway REST API, Lambda functions, DynamoDB, EventBridge, SQS and SNS, defined with Terraform modules and deployed per environment with Terragrunt. The API is protected by a Cognito user pool authorizer. This document is the overview and the resource inventory. Behavior is described in [functional.md](functional.md), operation and configuration in [technical.md](technical.md), decisions in [adr/](adr/).

## Context and flows

```mermaid
flowchart LR
    page([Webpage on CloudFront<br/>other repository]) -->|"Authorization: ID token"| apigw
    cognito[(Cognito user pool<br/>owned by the webpage repository)] -.->|"token validation"| apigw
    subgraph acct["One AWS account per environment, us-east-2"]
        waf["WAF web ACL (prod only)"] --> apigw["API Gateway REST<br/>stage dev | prod<br/>/api/v1 and /api/sls/v1"]
        apigw --> calc["Lambda calc-add / sub / mul / div"]
        apigw --> reader["Lambda history-reader"]
        calc -.->|CalculationPerformed| evb>"EventBridge bus + archive"]
        calc -.->|InternalErrorOccurred| evb
        evb -.-> sqs>"SQS history queue + DLQ"]
        sqs -.-> writer["Lambda history-writer"]
        writer --> ddb[("DynamoDB history table<br/>GSI by-occurred-at")]
        reader --> ddb
        evb -.->|error rule| sns>"SNS internal-errors topic"]
        reader & writer -.-> sns
        alarms["CloudWatch alarms"] -.-> sns
        sns -.-> email([Alert email])
        kms{{"KMS CMK"}}
        apigw -.->|publishes target| ssm[("SSM parameters<br/>/oecalc/env/api-backends/sls/*")]
    end
```

| Flow | Path |
|------|------|
| Resolve host name | Route 53 weighted records (shared-resources repository) point the API host name at one backend; this backend publishes its regional domain name and hosted zone ID in SSM so the shared-resources repository can build its record |
| Calculate | Client -> API Gateway (Cognito authorizer, body validation) -> `calc-*` Lambda -> response; the Lambda also publishes `CalculationPerformed` |
| Record history | EventBridge rule -> SQS queue (DLQ after repeated failures) -> `history-writer` -> DynamoDB |
| Read history | Client -> API Gateway -> `history-reader` -> DynamoDB query on `by-occurred-at` |
| Internal errors | `calc-*` publish `InternalErrorOccurred` -> EventBridge rule -> SNS; history Lambdas publish to SNS; alarms publish to SNS; SNS emails the alert address |

## Security boundaries

- Every API method except the CORS preflight (`OPTIONS`) requires a Cognito ID token. API Gateway validates it against one user pool (variable `COGNITO_USER_POOL_ID`); `calc-*` and `history-reader` also check that `token_use` is `id` and `aud` equals `COGNITO_APP_CLIENT_ID`. The pool and app client belong to the webpage repository; this repository only receives their identifiers.
- Each environment is deployed to its own AWS account by the GitHub environment of the branch (`develop` deploys dev, `main` deploys prod; on push only when the repository variable `DEPLOY_ON_PUSH` is `true`). Prod has a WAF web ACL on the stage; dev does not.
- There is no VPC. Data stores and queues are encrypted with one customer managed KMS key per environment. Lambda roles list only the actions and ARNs each function needs.

## Environments

| Setting | dev | prod |
|---------|-----|------|
| Region | us-east-2 | us-east-2 |
| API custom domain | `api.over-engineered-simple-calculator.dev.nube-segura.com` | `api.over-engineered-simple-calculator.nube-segura.com` |
| CORS allowed origin | `*` | `https://over-engineered-simple-calculator.nube-segura.com` |
| Stage throttling (rate / burst) | 20 / 40 | 50 / 100 |
| WAF web ACL | no | yes |
| X-Ray tracing | off | on (Lambdas and stage) |
| Log retention | 14 days | 90 days |
| EventBridge archive retention | 14 days | 30 days |
| KMS deletion window | 7 days | 30 days |
| DynamoDB point-in-time recovery, deletion protection, AWS Backup, Contributor Insights | off | on |

The values live in `aws/terraform/environments/dev/env.hcl` and `aws/terraform/environments/prod/env.hcl` (with regional settings in `<region>/region.hcl`); units and `aws/terraform/environments/common/` are identical for both. For Azure, configuration resides under `azure/terraform/environments/`.

## Resource inventory

Naming convention (from `aws/terraform/environments/root.hcl` and the modules): `<acronym>-<region code>-oecalc[-<descriptor>]-<env>`, where the region code is the region without dashes (`useast2`) and `<env>` is `dev` or `prod`. Examples below show the pattern with `<env>`. Account-dependent names use placeholders.

| Resource | IaC type | Name (pattern) | Purpose | Environments / dev vs prod |
|----------|----------|----------------|---------|----------------------------|
| Cognito authorizer | `securitySchemes.cognito` inside the OpenAPI `body` of `aws_api_gateway_rest_api` (type `cognito_user_pools`, header `Authorization`) | scheme `cognito` | Rejects missing, expired or foreign tokens with 401 | dev, prod |
| REST API | `aws_api_gateway_rest_api` | `apig-useast2-oecalc-<env>` | Routes `POST add/sub/mul/div` and `GET history` under every prefix of `base_paths` (`/api/sls/v1` and `/api/v1`), body validation, gateway responses | dev, prod |
| API deployment and stage | `aws_api_gateway_deployment`, `aws_api_gateway_stage` | stage `<env>` | Publishes the API; access logs; X-Ray | dev, prod; X-Ray prod only |
| Method settings | `aws_api_gateway_method_settings` | `*/*` | Metrics, error-level execution logs, throttling | dev 20/40, prod 50/100 |
| API access log group | `aws_cloudwatch_log_group` | `/aws/apigateway/apig-useast2-oecalc-<env>/access` | Access logs (include the token `sub`) | dev 14 d, prod 90 d |
| API Gateway CloudWatch role | `aws_iam_role`, `aws_iam_role_policy_attachment`, `aws_api_gateway_account` | `role-useast2-oecalc-apigw-cloudwatch-<env>` | Lets API Gateway write logs (one setting per account and region) | dev, prod (each has its own account) |
| Lambda invoke permissions | `aws_lambda_permission` (10: 5 routes per path prefix) | statements `AllowAPIGatewayInvoke` and `AllowAPIGatewayInvoke-p1` | API Gateway may invoke each `live` alias for its own method and path | dev, prod |
| 5XX alarm | `aws_cloudwatch_metric_alarm` | `alrm-useast2-oecalc-api-5xx-<env>` | API 5XX responses -> SNS | dev, prod |
| Custom domain | `aws_api_gateway_domain_name`, `aws_api_gateway_base_path_mapping` | domain from `api_domain_name` | Only way to reach the API; TLS 1.2; uses the shared certificate read from SSM | dev and prod, different domains (see Environments) |
| Published target | `aws_ssm_parameter` (2, standard) | `/oecalc/<env>/api-backends/sls/dns-name`, `/oecalc/<env>/api-backends/sls/hosted-zone-id` | Regional domain name and hosted zone ID of the custom domain, read by the shared-resources repository for its weighted record | dev, prod |
| Shared certificate ARN (read only) | `data.aws_ssm_parameter` | `/oecalc/<env>/api-certificate-arn` | Certificate owned by the shared-resources repository; the plan fails with a clear message if it is missing or not a regional ACM ARN | dev, prod |
| WAF web ACL, association, log group, logging | `aws_wafv2_web_acl`, `_web_acl_association`, `aws_cloudwatch_log_group`, `_web_acl_logging_configuration` | `waf-useast2-oecalc-api-<env>`; log group `aws-waf-logs-useast2-oecalc-api-<env>` | AWS managed rules (IP reputation, common, known bad inputs) and a per-IP rate limit (1000 per 5 minutes) | **prod only** |
| Lambda functions (6) | `aws_lambda_function` (python3.14, arm64, 256 MB) | `fnc-useast2-oecalc-<service>-<env>` with service in `calc-add`, `calc-sub`, `calc-mul`, `calc-div`, `history-reader`, `history-writer` | Business logic | dev, prod; X-Ray prod only; `COGNITO_APP_CLIENT_ID` is set on `calc-add`, `calc-sub`, `calc-mul`, `calc-div` and `history-reader` (not on `history-writer`) |
| Lambda aliases (6) | `aws_lambda_alias` | `live` | Stable target for API Gateway and SQS | dev, prod |
| Lambda execution roles (6) | `aws_iam_role`, `aws_iam_role_policy`, managed policy attachments | `role-useast2-oecalc-<service>-<env>` | Least-privilege execution role. | dev, prod |
| Lambda log groups (6) | `aws_cloudwatch_log_group` | `/aws/lambda/fnc-useast2-oecalc-<service>-<env>` | Logs, KMS-encrypted | dev 14 d, prod 90 d |
| Lambda alarms (12) | `aws_cloudwatch_metric_alarm` | `alrm-useast2-oecalc-<service>-errors-<env>`, `...-throttles-<env>` | Errors and throttles -> SNS | dev, prod |
| SQS event source mapping | `aws_lambda_event_source_mapping` | on `history-writer` | Batch 10, max concurrency 5, partial batch failures | dev, prod |
| Lambda layer | `aws_lambda_layer_version` | `lyr-useast2-oecalc-base-<env>` | Pinned third-party dependencies | dev, prod |
| KMS key and alias | `aws_kms_key`, `aws_kms_alias` | `alias/kms-useast2-oecalc-<env>` | Encryption of table, queues, topic and log groups | dev 7-day, prod 30-day deletion window |
| Event bus, archive | `aws_cloudwatch_event_bus`, `aws_cloudwatch_event_archive` (+ bus policy) | `evb-useast2-oecalc-<env>`, `evba-useast2-oecalc-<env>` | Async events | archive dev 14 d, prod 30 d |
| Internal-error rule and target | `aws_cloudwatch_event_rule`, `aws_cloudwatch_event_target` | `evr-useast2-oecalc-internal-errors-<env>` | `InternalErrorOccurred` -> SNS | dev, prod |
| Error topic, policy, email subscription | `aws_sns_topic`, `_topic_policy`, `_topic_subscription` | `sns-useast2-oecalc-internal-errors-<env>` | Alert delivery by email (`SUPPORT_EMAIL`) | dev, prod |
| Alert DLQ and alarm | `aws_sqs_queue`, `_queue_policy`, `aws_cloudwatch_metric_alarm` | `sqs-useast2-oecalc-alerts-dlq-<env>`, `alrm-useast2-oecalc-alerts-dlq-not-empty-<env>` | Failed alert deliveries | dev, prod |
| History queue, DLQ, redrive policy | `aws_sqs_queue` (2), `aws_sqs_queue_redrive_allow_policy`, `_queue_policy` | `sqs-useast2-oecalc-history-<env>`, `sqs-useast2-oecalc-history-dlq-<env>` | Buffer between EventBridge and `history-writer` | dev, prod |
| History subscription rule, target, DLQ alarm | `aws_cloudwatch_event_rule`, `_event_target`, `aws_cloudwatch_metric_alarm` | `evr-useast2-oecalc-history-subscription-<env>`, `alrm-useast2-oecalc-history-dlq-not-empty-<env>` | `CalculationPerformed` -> queue | dev, prod |
| History table | `aws_dynamodb_table` (on-demand, GSI `by-occurred-at`) | `tb-useast2-oecalc-history-<env>` | Calculation history | PITR, deletion protection prod only |
| Table alarms | `aws_cloudwatch_metric_alarm` | `alrm-useast2-oecalc-history-<key>-throttles-<env>` | Read and write throttles (table and index) | dev, prod |
| Contributor Insights | `aws_dynamodb_contributor_insights` | on table and index | Hot-key analysis | prod only |
| Backup vault, plan, selection, role | `aws_backup_vault`, `_backup_plan`, `_backup_selection`, `aws_iam_role` (+ policies) | `bkv-useast2-oecalc-history-<env>`, `bkp-useast2-oecalc-history-<env>`, `role-useast2-oecalc-history-backup-<env>` | Daily backup at 05:00 UTC | prod only |
| Terraform state bucket | created by Terragrunt (`remote_state`) | `bckt-useast2-tf-state-<env>-<account-id>` | Remote state, native locking | one per environment account |

## Architecture Diagrams

In accordance with architectural standards, architecture diagrams are strictly segregated:

- **Infrastructure Architecture:** See [docs/architecture-infrastructure.md](architecture-infrastructure.md) for full physical and network topology across AWS and Azure regions.
- **Security & Trust Boundaries:** See [docs/architecture-security.md](architecture-security.md) for IAM execution roles, Cognito token authentication boundaries, KMS envelope encryption, and EventBridge DLQ paths.
- **Components:** [architect_components.drawio](architect_components.drawio) (exported as [architect_components.png](architect_components.png)) shows the AWS components of the backend.
- **Layers:** [architect_layers.drawio](architect_layers.drawio) (exported as [architect_layers.png](architect_layers.png)) shows the layers of the backend.
- **GitHub Actions pipelines** (open in a browser; works offline): [workflows-flow-animation.html](workflows-flow-animation.html).
- **Scenario animation** (open in a browser; works offline): [architecture-scenarios.html](architecture-scenarios.html).
