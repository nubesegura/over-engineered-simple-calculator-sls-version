# Over-Engineered Simple Calculator (Serverless Version)

## Introduction
A basic calculator built as an event-driven, serverless microservice architecture. The deployable backend runs on AWS and is provisioned as infrastructure as code, either with **Terraform** modules orchestrated by **Terragrunt** or with an **AWS SAM** template. The repository has one root per cloud: `aws/` and `azure/`.

It is a demonstration project for industry best practices: if you can do it with a calculator, you can do it with any other project.

## Documentation

- [Architecture and resource inventory](docs/architecture.md)
- [Infrastructure Architecture Diagram](docs/architecture-infrastructure.md) (Physical & Cloud Topology)
- [Security Architecture Diagram](docs/architecture-security.md) (Trust Boundaries, IAM & Encryption)
- [Functional description](docs/functional.md) and [technical description](docs/technical.md)
- Decisions: [docs/adr/](docs/adr/)

## Architecture

Why "over-engineered"? Because computing `1 + 1` uses:

1. **Independent microservices**: each operation (add, sub, mul, div) is its own AWS Lambda function (Python 3.14, arm64, outside any VPC).
2. **Event-driven architecture**: after computing, the Lambda publishes a `CalculationPerformed` domain event to a custom **Amazon EventBridge** bus.
3. **Queue decoupling**: an EventBridge rule delivers the events to **Amazon SQS** (with a dead-letter queue and an alarm).
4. **Serverless persistence**: the `history-writer` Lambda reads the queue in batches and stores each calculation in an **Amazon DynamoDB** table (on-demand, encrypted with a customer managed KMS key) with an idempotent conditional write. `history-reader` serves the newest-first history from a global secondary index.
5. **Hexagonal architecture**: isolated Python packages `aws/src/calculator_core/` and `azure/src/calculator_core/` keep domain and use cases independent of cloud adapters, enforced by import-linter.
6. **Protected API**: API Gateway REST with an Amazon Cognito user pool authorizer on every method (plus a claims check in the Lambdas), a custom domain with TLS 1.2 in prod, and AWS WAF in prod.
7. **Multiple environments & Multi-Region ready (DRY)**: `dev` and `prod`, structured with `_global/` and active region `us-east-2/`. `aws/terraform/environments/common/` is the single source of unit configuration.
8. **Two IaC engines**: deployable with **Terragrunt** or with native **AWS SAM** (`aws/cloudformation/`), selected per environment by `IAC_TOOL`.

## Prerequisites

- An AWS account per environment and permissions to create IAM, Lambda, API Gateway, DynamoDB, SQS, SNS, EventBridge, KMS, ACM, Route 53, WAF and AWS Backup resources.
- [Terraform](https://developer.hashicorp.com/terraform/install) 1.16 and [Terragrunt](https://terragrunt.gruntwork.io/) 1.1 (the versions pinned in `.github/workflows`).
- [Python 3.14](https://www.python.org/downloads/) (the Terragrunt hooks package the Lambdas and build the dependency layer locally).
- AWS credentials for the target account.

## Deployment

### With GitHub Actions (recommended)
The workflows follow gitflow: a push to `develop` deploys `dev` and to `main` deploys `prod`. A push deploys only when the repository variable `DEPLOY_ON_PUSH` is `true` (otherwise a push runs nothing); a manual run of the workflow always deploys, after CI passes. Each GitHub environment needs:

| Name | Type | Purpose |
|------|------|---------|
| `ROLE_ARN` | Secret | Role assumed through OIDC in the environment's account |
| `COGNITO_USER_POOL_ID` | Variable | ID of the environment's Cognito user pool (format `<region>_<alphanumeric>`, same region as the API). The deployment fails if it is empty or malformed |
| `COGNITO_APP_CLIENT_ID` | Variable | ID of the Cognito app client the web page uses; it is the expected audience (`aud`) of the ID token |
| `AWS_REGION` | Variable | Region of the environment (must match `env.hcl`) |
| `AWS_ACCOUNT_ID` | Secret | Account the role must belong to |
| `SUPPORT_EMAIL` | Secret | Recipient of the alarms and internal error alerts |
| `ROUTE53_ZONE_ID` | Variable | Hosted zone of the custom domain (only where `env.hcl` sets `api_domain_name`, i.e. dev and prod; each zone lives in that environment's account) |
| `IAC_TOOL` | Variable | IaC deployment tool: `terraform` (executes Terragrunt) or `cloudformation` (executes AWS SAM) |

The user pool is not created in this repository. Both Cognito values come from the **webpage repository** deployment: copy them from the summary of that deployment into the same GitHub environment (`dev` or `prod`) here. There is no region variable: the pool must live in the same region and account as this API.

**Deployment order** (per environment):
1. Deploy the webpage repository (it creates the user pool and the app client).
2. Enter `COGNITO_USER_POOL_ID` and `COGNITO_APP_CLIENT_ID` in this repository's GitHub environment.
3. Deploy this repository.

The page and the API must match: the page sends a Cognito ID token, which this API requires. Deploy both in one coordinated window.

The ecs project uses the same two variable names (`COGNITO_USER_POOL_ID`, `COGNITO_APP_CLIENT_ID`) and the same ID-token rules described in "Using the API".

### By hand

#### Option A: Terraform / Terragrunt
1. Create `aws/terraform/environments/<env>/secrets.yml` (it is git-ignored) with the values the workflow would pass:
   ```yaml
   SUPPORT_EMAIL: "you@example.com"
   COGNITO_USER_POOL_ID: "<user pool id>"
   COGNITO_APP_CLIENT_ID: "<app client id>"
   ROUTE53_ZONE_ID: "<hosted zone id>"   # dev and prod only
   ```
2. With credentials for the environment's account:
   ```bash
   cd aws/terraform/environments/dev/us-east-2
   terragrunt run --all plan
   terragrunt run --all apply
   ```
   Terragrunt creates the state bucket `bckt-<region>-tf-state-<env>-<account>` on first use.

#### Option B: AWS SAM (CloudFormation)
```bash
cd aws/cloudformation
sam build --cached --parallel
sam deploy --config-env dev
```

3. The `api_base_url` output of `edge/api` (or SAM stack output) is the base URL: the custom domain in dev (`https://api.over-engineered-simple-calculator.dev.nube-segura.com/api/sls/v1`) and prod (`https://api.over-engineered-simple-calculator.nube-segura.com/api/sls/v1`). The same API also answers on the neutral prefix `/api/v1` (replace `/api/sls/v1` with `/api/v1`); both are checked by the smoke test. The certificate and host name records of the custom domain are owned by the shared-resources repository: deploy it first (see [docs/technical.md](docs/technical.md)).

## Using the API

Every method except the CORS preflight (`OPTIONS`) needs a Cognito **ID token** in the header `Authorization: Bearer <ID token>`. The access token is not accepted.

Two checks apply:
1. **API Gateway** (Cognito user pool authorizer): the token must be valid, not expired and issued by the pool in `COGNITO_USER_POOL_ID`. Otherwise it answers 401 without invoking any Lambda.
2. **Claims check in the Lambdas** (inbound adapter, before any use case): the claims must have `token_use` equal to `id` and `aud` equal to `COGNITO_APP_CLIENT_ID`. Otherwise the Lambda answers 401 with the standard error body (code `UNAUTHORIZED`); this is not notified as an internal error. A deployed Lambda without `COGNITO_APP_CLIENT_ID` fails at cold start.

```bash
ID_TOKEN="<ID token of a signed-in user of the pool>"
```

### Calculate
Operations: `add`, `sub`, `mul` and `div`.

```bash
curl -X POST "$API_BASE_URL/add" \
  -H "Content-Type: application/json" -H "Authorization: Bearer $ID_TOKEN" \
  -d '{"a": 5, "b": 10}'
```

```json
{
  "calculation_id": "7b0c7a8e-3f5e-4a53-9a0e-2f0d3c1b9e11",
  "operation": "add",
  "a": "5",
  "b": "10",
  "result": "15"
}
```

The result comes back immediately: the history is written asynchronously (EventBridge → SQS → DynamoDB).

### History
```bash
curl "$API_BASE_URL/history?limit=10" -H "Authorization: Bearer $ID_TOKEN"
```

Without a token (or with a token of another pool or app client) the API answers 401.

The response includes `next_cursor`; pass it as `cursor` to get the next page.

## Cost and cleanup

Everything is billed per use. The fixed cost is a few USD per month per environment (KMS key, CloudWatch alarms), plus WAF and AWS Backup in prod. To remove an environment:

```bash
cd aws/terraform/environments/dev/us-east-2
terragrunt run --all -- destroy
```

In prod the history table has deletion protection: set `table_deletion_protection` to `false` in `env.hcl` and apply before destroying.

## Destroying the dev environment

The manual workflow **Destroy DEV** (`.github/workflows/destroy-dev.yml`) tears down this repository's `dev` environment. The safety is inside the workflow:

1. Run it from the `develop` branch (Actions, Destroy DEV, Run workflow). The default mode is **plan**: it lists what would be destroyed and touches nothing.
2. Read the summary of the run. To destroy, run it again with mode **destroy** and type the name of this repository in `confirm`.
3. It uses the `dev` GitHub environment and the dev AWS account only; the account is verified before anything runs. There is no destroy workflow for `prod`.

Teardown order across the repositories: the backends (`ecs`, `sls`) first, then the web page (`webpage`), then `shared-resources` (certificate and DNS of the API). The Terraform state bucket and the GitHub variables and secrets are not removed.

Notes: the history table of dev is deleted with its data (dev has no deletion protection and no point-in-time recovery).
