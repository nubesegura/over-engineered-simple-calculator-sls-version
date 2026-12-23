# Architecture

Serverless backend of the calculator, one of several interchangeable backends behind the same API host name (traffic weights live in the shared-resources repository): API Gateway REST API, Lambda functions, DynamoDB, EventBridge, SQS and SNS, defined as CloudFormation templates (one root stack with four nested stacks) and deployed per environment by a reviewed change set. The API is protected by a Cognito user pool authorizer. This document is the overview and the resource inventory. Behavior is described in [functional.md](functional.md), operation and configuration in [technical.md](technical.md), decisions in [adr/](adr/).

## Context and flows

```mermaid
flowchart LR
    page([Webpage on CloudFront<br/>other repository]) -->|"Authorization: ID token"| apigw
    cognito[(Cognito user pool<br/>owned by the webpage repository)] -.->|"token validation"| apigw
    subgraph acct["One AWS account per environment, us-east-2"]
        waf["Regional web ACL for this API (prod, when published by the add-ons; not the portal)"] -.-> apigw["API Gateway REST<br/>stage dev | prod<br/>/api/v1 and /api/sls/v1"]
        apigw --> calc["Lambda calc-add / sub / mul / div"]
        apigw --> reader["Lambda history-reader"]
        calc -.->|CalculationPerformed| evb>"EventBridge bus + archive"]
        calc -.->|InternalErrorOccurred| evb
        reader & writer -.->|InternalErrorOccurred| evb
        evb -.-> sqs>"SQS history queue + DLQ"]
        sqs -.-> writer["Lambda history-writer"]
        writer --> ddb[("DynamoDB history table<br/>GSI by-occurred-at")]
        reader --> ddb
        evb -.->|rule internal-errors| sns>"SNS internal-errors topic"]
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
| Internal errors | `calc-*` and the history Lambdas send `InternalErrorOccurred` to the EventBridge bus -> rule `internal-errors` -> SNS (the functions have no permission to publish to SNS); alarms publish to SNS; SNS emails the alert address |

## Security boundaries

- Every API method except the CORS preflight (`OPTIONS`) requires a Cognito ID token. API Gateway validates it against one user pool (variable `COGNITO_USER_POOL_ID`); `calc-*` and `history-reader` also check that `token_use` is `id` and `aud` equals `COGNITO_APP_CLIENT_ID`. The pool and app client belong to the webpage repository; this repository only receives their identifiers.
- Each environment is deployed to its own AWS account by the GitHub environment of the branch (`develop` deploys dev, `main` deploys prod; on push only when the repository variable `DEPLOY_ON_PUSH` is `true`). Prod associates a regional web ACL to the stage when the add-ons publish one and its SSM name is recorded in `stacks.json` (the prod name is empty today, so no web ACL is associated); dev never does.
- There is no VPC. The table, queues and topic are encrypted with one customer managed KMS key per environment. Each Lambda has its own execution role with the account permissions boundary and an inline policy that lists only the actions and ARNs that function needs.
- Prod change protection: a change set guard, a root stack policy, nested stack policies on the history table and the key, termination protection and parameter rules (see [technical.md](technical.md)).

## Stacks

One root stack per environment, `stk-useast2-oecalc-sls-<env>`, holds only four nested stacks. Values between them pass as parameters set in the root template (no exports). Deploy order and content:

| Nested stack (logical id) | Template | Content |
|---|---|---|
| `SecurityStack` | `templates/nested/security.yaml` | KMS key and alias |
| `MessagingStack` | `templates/nested/messaging.yaml` | Event bus, bus policy, archive, error topic, queues, rules, DLQ alarms |
| `DataStack` | `templates/nested/data.yaml` | History table and its throttle alarms |
| `AppStack` | `templates/nested/app.yaml` | Layer, API, custom domain, functions and their roles, log groups, alarms, published target parameters |

The root outputs are `ApiBaseUrl`, `ApiRegionalDomainName`, `ApiId`, `EventBusArn`, `InternalErrorsTopicArn`, `HistoryTableArn` and `KmsKeyArn`; the scripts read only the first two. Provided by other repositories and only consumed here: the permissions boundary, the deploy role, the artifacts bucket, the API certificate and host name records, the Cognito pool, the API Gateway account role and the regional web ACL.

## Environments

| Setting | dev | prod |
|---------|-----|------|
| Region | us-east-2 | us-east-2 |
| API custom domain | `api.over-engineered-simple-calculator.dev.nube-segura.com` | `api.over-engineered-simple-calculator.nube-segura.com` |
| CORS allowed origin | `*` | `https://over-engineered-simple-calculator.nube-segura.com` |
| Stage throttling (rate / burst) | 20 / 40 | 50 / 100 |
| Web ACL association (this API, not the web portal) | no | when a regional web ACL is published |
| X-Ray tracing | off | on (Lambdas and stage) |
| Log retention | 14 days | 90 days |
| EventBridge archive retention | 14 days | 30 days |
| KMS deletion window | 7 days | 30 days |
| DynamoDB point-in-time recovery, deletion protection, Contributor Insights | off | on |
| Stack policies, termination protection | none (dev stays destroyable) | root, `DataStack`, `SecurityStack`; termination protection |
| Alarms | 19 | 20 (adds the API 4XX alarm) |

The values live in `aws/cloudformation/parameters/dev-us-east-2.json` and `prod-us-east-2.json`; the templates are identical for both environments, and the stack rules `ProdInvariants` and `DevInvariants` in `root.yaml` reject a parameter set that breaks the table above. The Terraform tree under `aws/terraform/` deploys the same backend when `IAC_TOOL` is `terraform` (unset means CloudFormation); this page describes the CloudFormation templates, and the [resource mapping](iac-resource-mapping.md) links both. For Azure, configuration resides under `azure/terraform/environments/`.

## Resource inventory

Naming convention (from the templates): `<acronym>-<region code>-oecalc[-<descriptor>]-<env>`, where the region code is the region without dashes (`useast2`) and `<env>` is `dev` or `prod`. Examples show the pattern with `<env>`. Account-dependent names use placeholders. The stacks carry the five mandatory tags (`team-owner`, `project-name`, `app-name`, `repo-name`, `env-type`) taken from the parameter file of the environment.

| Stack | Resource (logical id) | CloudFormation type | Name (pattern) | Purpose | dev vs prod |
|-------|-----------------------|---------------------|----------------|---------|-------------|
| root | `SecurityStack`, `MessagingStack`, `DataStack`, `AppStack` | `AWS::CloudFormation::Stack` | generated from `stk-useast2-oecalc-sls-<env>` | Nested stacks | dev, prod |
| security | `MainKmsKey`, `MainKmsKeyAlias` | `AWS::KMS::Key`, `AWS::KMS::Alias` | `alias/kms-useast2-oecalc-<env>` | Encryption of the table, queues and topic; annual rotation; the key policy limits usage to this account and to the services that use the key | deletion window 7 d dev, 30 d prod |
| messaging | `MainEventBus`, `MainEventBusPolicy`, `MainEventArchive` | `AWS::Events::EventBus`, `EventBusPolicy`, `Archive` | `evb-useast2-oecalc-<env>`, `evba-useast2-oecalc-<env>` | Async events; only this account puts events | archive 14 d dev, 30 d prod |
| messaging | `InternalErrorsTopic`, `InternalErrorsTopicPolicy` (+ email subscription) | `AWS::SNS::Topic`, `TopicPolicy` | `sns-useast2-oecalc-internal-errors-<env>` | Alert delivery by email (`SUPPORT_EMAIL`); encrypted; TLS required | dev, prod |
| messaging | `InternalErrorsRule` | `AWS::Events::Rule` | `evr-useast2-oecalc-internal-errors-<env>` | `InternalErrorOccurred` to the topic | dev, prod |
| messaging | `AlertsDlq`, `AlertsDlqPolicy`, `AlertsDlqNotEmptyAlarm` | `AWS::SQS::Queue`, `QueuePolicy`, `AWS::CloudWatch::Alarm` | `sqs-useast2-oecalc-alerts-dlq-<env>`, `alrm-useast2-oecalc-alerts-dlq-not-empty-<env>` | Failed alert deliveries | dev, prod |
| messaging | `HistoryQueue`, `HistoryQueuePolicy`, `HistoryDlq`, `HistoryDlqPolicy`, `HistoryDlqNotEmptyAlarm` | `AWS::SQS::Queue` (2), `QueuePolicy` (2), `AWS::CloudWatch::Alarm` | `sqs-useast2-oecalc-history-<env>`, `sqs-useast2-oecalc-history-dlq-<env>`, `alrm-useast2-oecalc-history-dlq-not-empty-<env>` | Buffer between EventBridge and `history-writer`; DLQ after 3 receives; encrypted; TLS required | dev, prod |
| messaging | `CalculationPerformedRule` | `AWS::Events::Rule` | `evr-useast2-oecalc-calc-performed-<env>` | `CalculationPerformed` to the history queue, with retry and a DLQ for undeliverable events | dev, prod |
| data | `HistoryTable` | `AWS::DynamoDB::Table` (on-demand, GSI `by-occurred-at`) | `tb-useast2-oecalc-history-<env>` | Calculation history; encrypted with the key | point-in-time recovery, deletion protection and Contributor Insights (table and index) in prod only |
| data | 4 table alarms | `AWS::CloudWatch::Alarm` | `alrm-useast2-oecalc-history-{read,write,by-occurred-at-read,by-occurred-at-write}-throttles-<env>` | Throttles of the table and the index | dev, prod |
| app | `BaseLayer` | `AWS::Serverless::LayerVersion` | `lyr-useast2-oecalc-base-<env>` | Pinned third-party dependencies; versions are retained | dev, prod |
| app | Functions (6): `CalcAdd`, `CalcSub`, `CalcMul`, `CalcDiv`, `HistoryWriter`, `HistoryReader` | `AWS::Serverless::Function` (python3.14, arm64, 256 MB; timeouts 5 s and 10 s) | `fnc-useast2-oecalc-<service>-<env>` with service in `calc-add`, `calc-sub`, `calc-mul`, `calc-div`, `history-writer`, `history-reader` | Business logic; `COGNITO_APP_CLIENT_ID` on `calc-*` and `history-reader`; a version and the `live` alias are published per change | X-Ray prod only |
| app | Function roles (6) | `AWS::IAM::Role` with one inline policy | `iamr-useast2-oecalc-<service>-<env>`, policy `iamp-useast2-oecalc-<service>-<env>` | One least-privilege role per function with the account permissions boundary; no managed policy | dev, prod (X-Ray statement in prod only) |
| app | Function log groups (6) | `AWS::Logs::LogGroup` | `/aws/lambda/fnc-useast2-oecalc-<service>-<env>` | Logs | 14 d dev, 90 d prod |
| app | Event source mapping | created by the SAM event of `HistoryWriter` | on the `history-writer` alias | Batch 10, max concurrency 5, partial batch failures | dev, prod |
| app | `CalculatorApi` (+ deployment, stage `<env>`, Cognito authorizer, request validator and gateway responses) | `AWS::Serverless::Api` | `apig-useast2-oecalc-<env>` | Routes `POST add/sub/mul/div` and `GET history` under `/api/sls/v1` and `/api/v1`; body validation; the `execute-api` endpoint is disabled; access logs, error execution logs, metrics, throttling | X-Ray prod only; throttling 20/40 dev, 50/100 prod |
| app | `ApiAccessLogGroup`, `ApiExecutionLogGroup` | `AWS::Logs::LogGroup` | `/aws/apigateway/apig-useast2-oecalc-<env>/access`, `API-Gateway-Execution-Logs_<api id>/<env>` | API logs (the access log records the token `sub`) | 14 d dev, 90 d prod |
| app | `ApiCustomDomain`, `ApiBasePathMapping` | `AWS::ApiGateway::DomainName`, `BasePathMapping` | domain from `ApiDomainName` | Only way to reach the API; TLS 1.2; certificate read from SSM | dev and prod, different domains |
| app | `TargetDnsNameParameter`, `TargetHostedZoneIdParameter` | `AWS::SSM::Parameter` | `/oecalc/<env>/api-backends/sls/dns-name`, `/oecalc/<env>/api-backends/sls/hosted-zone-id` | Regional domain name and hosted zone ID read by the shared-resources repository for its weighted record | dev, prod |
| app | `ApiWebAclAssociation` | `AWS::WAFv2::WebACLAssociation` | association to the regional web ACL of the add-ons | Associates the prod stage when `WebAclArn` is set | prod, optional |
| app | Lambda alarms (12), `Api5xxAlarm` | `AWS::CloudWatch::Alarm` | `alrm-useast2-oecalc-<service>-errors-<env>`, `...-throttles-<env>`, `alrm-useast2-oecalc-api-5xx-<env>` | Errors, throttles and API 5XX to the topic | dev, prod |
| app | `Api4xxAlarm` | `AWS::CloudWatch::Alarm` | `alrm-useast2-oecalc-api-4xx-prod` | API 4XX responses above 300 in 5 minutes | prod only |
| - (not a resource) | Stack policies | `templates/stack-policy-root-prod.json`, `-data-prod.json`, `-security-prod.json` | - | Deny replacement and deletion of the four nested stacks, of `HistoryTable` and of the key and its alias | prod only |
| - (outside the stacks) | Packaged templates and code | objects in the add-ons artifacts bucket | prefix `over-engineered-simple-calculator-sls-version/<env>/` | Source of the nested stacks | dev, prod |

Not created by this repository: web ACL, WAF logging, AWS Backup, the API Gateway account role, the permissions boundary, the deploy role, the artifacts bucket, the certificate and DNS records, the Cognito pool. Alarms per environment: 19 in dev and 20 in prod. Resources fixed by `RoleName`, `FunctionName`, `TableName`, `QueueName` and similar properties cannot be renamed without replacement, which the change set guard refuses.

## Architecture Diagrams

In accordance with architectural standards, architecture diagrams are strictly segregated:

- **Infrastructure Architecture:** See [docs/architecture-infrastructure.md](architecture-infrastructure.md) for full physical and network topology across AWS and Azure regions.
- **Security & Trust Boundaries:** See [docs/architecture-security.md](architecture-security.md) for IAM execution roles, Cognito token authentication boundaries, KMS envelope encryption, and EventBridge DLQ paths.
- **Components:** [architect_components.drawio](architect_components.drawio) (exported as [architect_components.png](architect_components.png)) shows the AWS components of the backend.
- **Layers:** [architect_layers.drawio](architect_layers.drawio) (exported as [architect_layers.png](architect_layers.png)) shows the layers of the backend.
- **GitHub Actions pipelines** (open in a browser; works offline): [workflows-flow-animation.html](workflows-flow-animation.html).
- **Scenario animation** (open in a browser; works offline): [architecture-scenarios.html](architecture-scenarios.html).
- **Stacks map** (open in a browser; works offline): [stacks-map.html](stacks-map.html) shows every resource of the root and nested stacks in dev and prod and where each one is drawn.
