# IaC resource mapping - Terraform and CloudFormation

The AWS infrastructure of this repository is written twice: CloudFormation with the SAM transform (`aws/cloudformation/`)
and Terraform with Terragrunt (`aws/terraform/`). The Terraform components call blocks of
[`nubesegura-terraform-modules`](https://github.com/nubesegura/nubesegura-terraform-modules). This page shows where each
piece of one tool is in the other, so a change can be carried across.

The deploy workflow picks the tool from the `IAC_TOOL` variable of the GitHub environment; when it is unset,
CloudFormation deploys.

## Units and stacks

| Terragrunt unit (`aws/terraform/environments/<env>/us-east-2/`) | Terraform component (`modules/components/`) | CloudFormation stack (`templates/`) |
|---|---|---|
| `platform/security` | `security` | `nested/security.yaml` (`SecurityStack`) |
| `platform/messaging` | `messaging` | `nested/messaging.yaml` (`MessagingStack`) |
| `platform/data` | `data` | `nested/data.yaml` (`DataStack`) |
| `services/functions` | `functions` | `nested/app.yaml` (`AppStack`), function part |
| `edge/api` | `api` | `nested/app.yaml` (`AppStack`), API part |
| `root.hcl` and the `dependency` blocks | - | `root.yaml` (the four `AWS::CloudFormation::Stack` resources, wired by `Outputs` and `Parameters`) |

CloudFormation keeps the API and the functions in one stack because SAM builds the API from the function events.
Terraform uses two units: `edge/api` reads the function aliases from `services/functions` through a `dependency` block.

## Blocks

The pins are recorded in `aws/terraform/block-pins.txt` (release tag and commit). Components declare no resource of their
own: every resource comes from a block.

| Block (`blocks/`) | Tag | Module names (component) | CloudFormation resources it replaces |
|---|---|---|---|
| `kms-key` | `v0.4.0` | `kms_key` (security) | `AWS::KMS::Key`, `AWS::KMS::Alias` |
| `event-bus` | `v0.4.0` | `event_bus` (messaging) | `AWS::Events::EventBus`, `AWS::Events::EventBusPolicy`, `AWS::Events::Archive` |
| `sns-topic` | `v0.4.0` | `errors_topic` (messaging) | `AWS::SNS::Topic`, `AWS::SNS::TopicPolicy` |
| `sqs-queue` | `v0.4.0` | `alerts_dlq`, `history_dlq`, `history_queue` (messaging) | `AWS::SQS::Queue`, `AWS::SQS::QueuePolicy`, DLQ `AWS::CloudWatch::Alarm` |
| `eventbridge-rule` | `v0.4.0` | `internal_errors_rule`, `calculation_rule` (messaging) | `AWS::Events::Rule` |
| `dynamodb-table` | `v0.4.0` | `table` (data) | `AWS::DynamoDB::Table`, throttle `AWS::CloudWatch::Alarm` |
| `lambda-layer` | `v0.4.0` | `layer` (functions) | `AWS::Serverless::LayerVersion` |
| `lambda-function` | `v0.4.0` | `function` (functions, `for_each`) | `AWS::Serverless::Function`, `AWS::IAM::Role`, `AWS::Logs::LogGroup`, function alarms |
| `rest-api` | `v0.4.0` | `rest_api` (api) | `AWS::Serverless::Api`, domain, mapping, web ACL association, SSM parameters, API log groups and alarms |

## Resource types

How to read the **Kind** column:

- **1:1** - one resource in each tool.
- **Property** - a separate resource in Terraform, a property of another resource in CloudFormation.
- **SAM** - CloudFormation creates it from a SAM resource (`AWS::Serverless::*`).
- **Reference** - not a managed resource in either tool: a lookup.

### security

| Terraform address | Block | CloudFormation logical id and type | Kind |
|---|---|---|---|
| `module.kms_key` -> `aws_kms_key.this` | `kms-key` | `MainKmsKey` `AWS::KMS::Key` | 1:1 |
| `module.kms_key` -> `aws_kms_alias.this` | `kms-key` | `MainKmsKeyAlias` `AWS::KMS::Alias` | 1:1 |

### messaging

| Terraform address | Block | CloudFormation logical id and type, or property | Kind |
|---|---|---|---|
| `module.event_bus` -> `aws_cloudwatch_event_bus.this` | `event-bus` | `MainEventBus` `AWS::Events::EventBus` | 1:1 |
| `module.event_bus` -> `aws_cloudwatch_event_bus_policy.this` | `event-bus` | `MainEventBusPolicy` `AWS::Events::EventBusPolicy` | 1:1 |
| `module.event_bus` -> `aws_cloudwatch_event_archive.this` | `event-bus` | `MainEventArchive` `AWS::Events::Archive` | 1:1 |
| `module.errors_topic` -> `aws_sns_topic.this` | `sns-topic` | `InternalErrorsTopic` `AWS::SNS::Topic` | 1:1 |
| `module.errors_topic` -> `aws_sns_topic_policy.this` | `sns-topic` | `InternalErrorsTopicPolicy` `AWS::SNS::TopicPolicy` | 1:1 |
| `module.errors_topic` -> `aws_sns_topic_subscription.email` | `sns-topic` | `Subscription` of `InternalErrorsTopic` | Property |
| `module.alerts_dlq` -> `aws_sqs_queue.this`, `aws_sqs_queue_policy.this` | `sqs-queue` | `AlertsDlq` `AWS::SQS::Queue`, `AlertsDlqPolicy` `AWS::SQS::QueuePolicy` | 1:1 |
| `module.alerts_dlq` -> `aws_cloudwatch_metric_alarm.not_empty` | `sqs-queue` | `AlertsDlqNotEmptyAlarm` `AWS::CloudWatch::Alarm` | 1:1 |
| `module.history_dlq` -> `aws_sqs_queue.this`, `aws_sqs_queue_policy.this` | `sqs-queue` | `HistoryDlq` `AWS::SQS::Queue`, `HistoryDlqPolicy` `AWS::SQS::QueuePolicy` | 1:1 |
| `module.history_dlq` -> `aws_cloudwatch_metric_alarm.not_empty` | `sqs-queue` | `HistoryDlqNotEmptyAlarm` `AWS::CloudWatch::Alarm` | 1:1 |
| `module.history_queue` -> `aws_sqs_queue.this`, `aws_sqs_queue_policy.this` | `sqs-queue` | `HistoryQueue` `AWS::SQS::Queue`, `HistoryQueuePolicy` `AWS::SQS::QueuePolicy` | 1:1 |
| `module.internal_errors_rule` -> `aws_cloudwatch_event_rule.this` | `eventbridge-rule` | `InternalErrorsRule` `AWS::Events::Rule` | 1:1 |
| `module.calculation_rule` -> `aws_cloudwatch_event_rule.this` | `eventbridge-rule` | `CalculationPerformedRule` `AWS::Events::Rule` | 1:1 |
| both rules -> `aws_cloudwatch_event_target.this` | `eventbridge-rule` | `Targets` of the rule | Property |

### data

| Terraform address | Block | CloudFormation logical id and type, or property | Kind |
|---|---|---|---|
| `module.table` -> `aws_dynamodb_table.this` | `dynamodb-table` | `HistoryTable` `AWS::DynamoDB::Table` | 1:1 |
| `module.table` -> `aws_dynamodb_contributor_insights.table`, `.index` | `dynamodb-table` | `ContributorInsightsSpecification` of `HistoryTable` and of its index | Property |
| `module.table` -> `aws_cloudwatch_metric_alarm.throttles` (table) | `dynamodb-table` | `HistoryReadThrottlesAlarm`, `HistoryWriteThrottlesAlarm` `AWS::CloudWatch::Alarm` | 1:1 |
| `module.table` -> `aws_cloudwatch_metric_alarm.throttles` (index) | `dynamodb-table` | `HistoryByOccurredAtReadThrottlesAlarm`, `HistoryByOccurredAtWriteThrottlesAlarm` `AWS::CloudWatch::Alarm` | 1:1 |

### functions

`<Fn>` stands for `CalcAdd`, `CalcSub`, `CalcMul`, `CalcDiv`, `HistoryWriter` and `HistoryReader`; `<svc>` is the matching
`for_each` key (`calc-add` ... `history-reader`).

| Terraform address | Block | CloudFormation logical id and type, or property | Kind |
|---|---|---|---|
| `module.layer` -> `aws_lambda_layer_version.this` | `lambda-layer` | `BaseLayer` `AWS::Serverless::LayerVersion` | SAM |
| `module.function["<svc>"]` -> `aws_iam_role.this` | `lambda-function` | `<Fn>Role` `AWS::IAM::Role` | 1:1 |
| `module.function["<svc>"]` -> `aws_iam_role_policy.this` | `lambda-function` | `Policies` of `<Fn>Role` | Property |
| `module.function["<svc>"]` -> `aws_cloudwatch_log_group.this` | `lambda-function` | `<Fn>LogGroup` `AWS::Logs::LogGroup` | 1:1 |
| `module.function["<svc>"]` -> `aws_lambda_function.this` | `lambda-function` | `<Fn>Function` `AWS::Serverless::Function` (function and version) | SAM |
| `module.function["<svc>"]` -> `aws_lambda_alias.live` | `lambda-function` | `AutoPublishAlias: live` in `Globals` | SAM |
| `module.function["history-writer"]` -> `aws_lambda_event_source_mapping.queue` | `lambda-function` | `Events` of type `SQS` on `HistoryWriterFunction` | SAM |
| `module.function["<svc>"]` -> `aws_cloudwatch_metric_alarm.this` | `lambda-function` | `<Fn>ErrorsAlarm`, `<Fn>ThrottlesAlarm` `AWS::CloudWatch::Alarm` | 1:1 |

### api

| Terraform address | Block | CloudFormation logical id and type, or property | Kind |
|---|---|---|---|
| `module.rest_api` -> `aws_api_gateway_rest_api.this` (OpenAPI `body`) | `rest-api` | `CalculatorApi` `AWS::Serverless::Api` (`Auth`, `Models`, `Cors`, `GatewayResponses`, function `Events`) | SAM |
| `module.rest_api` -> `aws_api_gateway_deployment.this`, `aws_api_gateway_stage.this` | `rest-api` | Created by `CalculatorApi` | SAM |
| `module.rest_api` -> `aws_api_gateway_method_settings.all` | `rest-api` | `MethodSettings` of `CalculatorApi` | Property |
| `module.rest_api` -> `aws_lambda_permission.invoke` (route and base path) | `rest-api` | `Events` of type `Api` on the functions (one permission per event) | SAM |
| `module.rest_api` -> `aws_cloudwatch_log_group.access` | `rest-api` | `ApiAccessLogGroup` `AWS::Logs::LogGroup` | 1:1 |
| `module.rest_api` -> `aws_cloudwatch_log_group.execution` | `rest-api` | `ApiExecutionLogGroup` `AWS::Logs::LogGroup` | 1:1 |
| `module.rest_api` -> `aws_api_gateway_domain_name.this` | `rest-api` | `ApiCustomDomain` `AWS::ApiGateway::DomainName` | 1:1 |
| `module.rest_api` -> `aws_api_gateway_base_path_mapping.root` | `rest-api` | `ApiBasePathMapping` `AWS::ApiGateway::BasePathMapping` | 1:1 |
| `module.rest_api` -> `aws_wafv2_web_acl_association.this` | `rest-api` | `ApiWebAclAssociation` `AWS::WAFv2::WebACLAssociation` | 1:1 |
| `module.rest_api` -> `aws_cloudwatch_metric_alarm.api_5xx`, `api_4xx` | `rest-api` | `Api5xxAlarm`, `Api4xxAlarm` `AWS::CloudWatch::Alarm` | 1:1 |
| `module.rest_api` -> `aws_ssm_parameter.published` | `rest-api` | `TargetDnsNameParameter`, `TargetHostedZoneIdParameter` `AWS::SSM::Parameter` | 1:1 |
| `module.rest_api` -> `data.aws_ssm_parameter.certificate` | `rest-api` | Dynamic reference `{{resolve:ssm:...}}` in `ApiCustomDomain` | Reference |

The web ACL, the certificate, the Cognito user pool, the permissions boundary and the artifacts bucket belong to the
account baseline or to the shared resources. Neither tool creates them.

## Inputs and outputs

| Terraform input or output | CloudFormation parameter or output |
|---|---|
| `env_type` (and the stage name the `rest-api` block derives from it) | `EnvironmentType`, `StageName` |
| `context`, `region_code` | `Context`, `StrippedRegion` |
| `permissions_boundary_name`, `log_retention_days`, `enable_xray` | `PermissionsBoundaryName`, `LogRetentionDays`, `EnableXRay` |
| `kms_deletion_window_days`, `archive_retention_days` | `KmsDeletionWindowDays`, `EventArchiveRetentionDays` |
| `point_in_time_recovery`, `deletion_protection`, `contributor_insights` | `TablePointInTimeRecovery`, `TableDeletionProtection`, `TableContributorInsights` |
| `throttling.rate_limit`, `throttling.burst_limit` | `ApiThrottlingRateLimit`, `ApiThrottlingBurstLimit` |
| `cors_allow_origin`, `cognito_user_pool_id`, `cognito_app_client_id` | `CorsAllowOrigin`, `CognitoUserPoolId`, `CognitoAppClientId` |
| `domain_name`, `web_acl_arn`, `alarm_topic_arn` | `ApiDomainName`, `WebAclArn`, `AlarmTopicArn` |
| `alert_email` (`TF_VAR_alert_email`) | `SupportEmail` |
| `kms_key_arn` (the key id is cut from it) | `KmsKeyId` (messaging, data), `KmsKeyArn` (app) |
| output `kms_key_id`, `kms_key_arn` | output `KmsKeyId`, `KmsKeyArn` |
| output `event_bus_name`, `event_bus_arn`, `error_topic_arn` | output `EventBusName`, `EventBusArn`, `InternalErrorsTopicArn` |
| output `history_queue_name`, `history_queue_arn` | output `HistoryQueueName`, `HistoryQueueArn` |
| output `table_name`, `table_arn` | output `HistoryTableName`, `HistoryTableArn` |
| output `api_id`, `api_base_url`, `api_regional_domain_name` | output `ApiId`, `ApiBaseUrl`, `ApiRegionalDomainName` |

## Only in one tool

| Item | Tool | Why |
|---|---|---|
| `SecurityStack`, `MessagingStack`, `DataStack`, `AppStack` (`AWS::CloudFormation::Stack`) | CloudFormation | Terragrunt units take the place of nested stacks |
| `data` lookups of partition, Region and account in the blocks | Terraform | Pseudo parameters (`AWS::Partition`, `AWS::Region`, `AWS::AccountId`) need no lookup |
| `data` sources inside the `check` blocks of the components | Terraform | Read-only verification of what was applied |

No template is left without a Terraform counterpart.

## Language constructs

| Terraform / Terragrunt | CloudFormation |
|---|---|
| `variable` and Terragrunt `inputs` | `Parameters` and `parameters/<env>-us-east-2.json` |
| `output` and `dependency` | `Outputs`, `!GetAtt <Stack>.Outputs.<name>` in `root.yaml` |
| `count` / `for_each` | `Conditions` and `Condition:` on the resource, one resource per item |
| `check` blocks and variable `validation` | `Rules` in `root.yaml` |
| Remote state in S3 | The stack itself |
| Plan guard (`aws/terraform/guard/denylist.json`) | Prod stack policies (`stack-policy-*-prod.json`) |

## Keeping both in step

- A new resource is added in both tools in the same change, and this page gets its row. A change inside a block is made in
  `nubesegura-terraform-modules` and reaches this repository with a new pin.
- A **Property** row means the change goes to a different place in each tool.
- A **SAM** row has no explicit CloudFormation resource: check the change in the processed template
  (`sam validate` or the packaged template), not only in `app.yaml`.
