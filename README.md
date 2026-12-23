# Over-Engineered Simple Calculator (Serverless Version)

## Introduction
A basic calculator built as an event-driven, serverless microservice architecture. The deployable backend runs on AWS and is provisioned as infrastructure as code with **AWS CloudFormation** (AWS SAM for the packaging): one root stack per environment with four nested stacks. The same backend is also written in **Terraform**, orchestrated by **Terragrunt**; the `IAC_TOOL` variable of each GitHub environment selects the tool, and CloudFormation is used when it is unset. The repository has one root per cloud: `aws/` and `azure/`.

It is a demonstration project for industry best practices: if you can do it with a calculator, you can do it with any other project.

## Documentation

- [Architecture and resource inventory](docs/architecture.md)
- [Infrastructure Architecture Diagram](docs/architecture-infrastructure.md) (Physical & Cloud Topology)
- [Security Architecture Diagram](docs/architecture-security.md) (Trust Boundaries, IAM & Encryption)
- [Functional description](docs/functional.md) and [technical description](docs/technical.md)
- [IaC resource mapping](docs/iac-resource-mapping.md) (Terraform and CloudFormation)
- Decisions: [docs/adr/](docs/adr/)

## Architecture

Why "over-engineered"? Because computing `1 + 1` uses:

1. **Independent microservices**: each operation (add, sub, mul, div) is its own AWS Lambda function (Python 3.14, arm64, outside any VPC).
2. **Event-driven architecture**: after computing, the Lambda publishes a `CalculationPerformed` domain event to a custom **Amazon EventBridge** bus.
3. **Queue decoupling**: an EventBridge rule delivers the events to **Amazon SQS** (with a dead-letter queue and an alarm).
4. **Serverless persistence**: the `history-writer` Lambda reads the queue in batches and stores each calculation in an **Amazon DynamoDB** table (on-demand, encrypted with a customer managed KMS key) with an idempotent conditional write. `history-reader` serves the newest-first history from a global secondary index.
5. **Hexagonal architecture**: isolated Python packages `aws/src/calculator_core/` and `azure/src/calculator_core/` keep domain and use cases independent of cloud adapters, enforced by import-linter.
6. **Protected API**: API Gateway REST with an Amazon Cognito user pool authorizer on every method (plus a claims check in the Lambdas), a custom domain with TLS 1.2, and an optional regional AWS WAF web ACL association in prod (see [docs/technical.md](docs/technical.md)).
7. **Multiple environments**: `dev` and `prod`, each in its own AWS account, with one parameter file per environment under `aws/cloudformation/parameters/`.
8. **Root and nested stacks**: `security` (KMS), `messaging` (EventBridge, SNS, SQS), `data` (DynamoDB) and `app` (Lambda, API Gateway), deployed as one reviewed change set by `aws/scripts/cfn_deploy.py`. Each function has its own least-privilege IAM role.

## Prerequisites

- An AWS account per environment with the account baseline (permissions boundary, deploy role for GitHub OIDC), the SAM artifacts bucket published in SSM (`/addons/org/sam-artifacts/bucket-name`) and the API certificate published by the shared-resources repository (`/oecalc/<env>/api-certificate-arn`). The deploy checks them first and stops with the next step when one is missing.
- [Python 3.14](https://www.python.org/downloads/) (the scripts in `aws/scripts` build the dependency layer and the function packages, and run the deployment).
- AWS SAM CLI and the script dependencies, installed from the hash-locked files in `aws/scripts/locks` (`requirements-sam.txt`, `requirements-runtime.txt`).
- AWS credentials for the target account (only for a manual deployment).
- Optional, to validate the Terraform tree offline (the workflows install their own copies for the Terraform path): [Terraform](https://developer.hashicorp.com/terraform/install) 1.16 and [Terragrunt](https://terragrunt.gruntwork.io/) 1.1 (the versions pinned in `.github/workflows`).

## Deployment

### With GitHub Actions (recommended)
The workflows follow gitflow: a push to `develop` deploys `dev` and to `main` deploys `prod`. A push deploys only when the repository variable `DEPLOY_ON_PUSH` is `true` (otherwise a push runs nothing); a manual run of the workflow always runs CI and then deploys. Deploy DEV can also be started in the mode `review-only`: with CloudFormation it builds the change set, checks it and deletes it; with Terraform it plans and guards every unit; neither applies anything. Prod is refused until the `prod` environment holds the rehearsal evidence of the selected tool: `PROD_NESTED_POLICY_REHEARSAL` set to `passed` for CloudFormation, `PROD_TF_GUARD_REHEARSAL` for Terraform (see [docs/technical.md](docs/technical.md)). Only one tool can own an environment: a run stops when the other tool already has resources there, and the first deployment with a tool is a manual run. Each GitHub environment needs:

| Name | Type | Purpose |
|------|------|---------|
| `ROLE_ARN` | Secret | Role assumed through OIDC in the environment's account |
| `COGNITO_USER_POOL_ID` | Variable | ID of the environment's Cognito user pool (format `<region>_<alphanumeric>`, same region as the API). The deployment fails if it is empty |
| `COGNITO_APP_CLIENT_ID` | Variable | ID of the Cognito app client the web page uses; it is the expected audience (`aud`) of the ID token |
| `AWS_REGION` | Variable | Region of the environment; the stacks and scripts are fixed to `us-east-2` and the deploy rejects any other value |
| `AWS_ACCOUNT_ID` | Secret | Account the role must belong to |
| `SUPPORT_EMAIL` | Secret | Recipient of the alarms and internal error alerts |
| `IAC_TOOL` | Variable (optional) | `cloudformation` (default when unset) or `terraform`, for `dev` and `prod`; any other value stops the deploy and destroy workflows before any AWS call |

Repository-level variables: `DEPLOY_ON_PUSH` (`true` to deploy on push) `RUN_CI_ON_GITHUB` (`false` skips the CI jobs started by pushes and pull requests; see [docs/technical.md](docs/technical.md)) and `SKIP_SNYK` (`false` turns on the Snyk job of the security scan; unset skips it). `PROD_NESTED_POLICY_REHEARSAL` and `PROD_TF_GUARD_REHEARSAL` are variables of the `prod` environment only. The DNS records of the API host name belong to the shared-resources repository, so no hosted zone value is needed here.

The user pool is not created in this repository. Both Cognito values come from the **webpage repository** deployment: copy them from the summary of that deployment into the same GitHub environment (`dev` or `prod`) here. There is no region variable: the pool must live in the same region and account as this API.

**Deployment order** (per environment):
1. Deploy the webpage repository (it creates the user pool and the app client).
2. Enter `COGNITO_USER_POOL_ID` and `COGNITO_APP_CLIENT_ID` in this repository's GitHub environment.
3. Deploy this repository.

The page and the API must match: the page sends a Cognito ID token, which this API requires. Deploy both in one coordinated window.

The ecs project uses the same two variable names (`COGNITO_USER_POOL_ID`, `COGNITO_APP_CLIENT_ID`) and the same ID-token rules described in "Using the API".

### By hand

#### CloudFormation (the default)
With credentials for the environment's account (session of one hour at most), from the repository root:
```bash
export COGNITO_USER_POOL_ID="<user pool id>" COGNITO_APP_CLIENT_ID="<app client id>" SUPPORT_EMAIL="<alert address>"
python -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r aws/scripts/locks/requirements-runtime.txt
# SAM CLI pins its own boto3: install it in a second venv and put only its `sam` executable on PATH
python -m venv .venv/sam && .venv/sam/bin/pip install --require-hashes -r aws/scripts/locks/requirements-sam.txt
mkdir -p .venv/sam-bin && ln -sf "$PWD/.venv/sam/bin/sam" .venv/sam-bin/sam && export PATH="$PWD/.venv/sam-bin:$PATH"
python aws/scripts/cfn_build.py --env dev                     # function packages, layer, built templates, digest
python aws/scripts/front_checks.py --env dev --bucket         # boundary, old layout, artifacts bucket (read-only)
python aws/scripts/cfn_deploy.py deploy --env dev --review-only   # change set + guard, nothing executed
python aws/scripts/cfn_deploy.py deploy --env dev             # reviewed change set, execution, post-deploy checks
python aws/scripts/smoke_test.py --domain <api domain> --regional-domain <regional domain>
```
Deploy modes: `deploy` (default) and `--review-only` (dev only). The deploy script:
1. checks that the certificate parameter exists;
2. assembles the parameters (`aws/cloudformation/parameters/<env>-us-east-2.json` plus the three run-time values) and the five stack tags;
3. packages with `sam build` and `sam package` into the artifacts bucket under `<repository>/<env>`;
4. creates one root change set that includes the nested change sets, runs the guard, which refuses any replacement or removal outside a short closed list of generated resources (new layer, function and API deployment versions), and then checks each nested template against the packaged one;
5. executes the root change set and, in prod, sets the root stack policy, the nested stack policies of `DataStack` and `SecurityStack` and termination protection, each read back;
6. checks that the `live` alias of every function equals `$LATEST` and, in prod, the web ACL association of the stage; it hands `ApiBaseUrl` and `ApiRegionalDomainName` to the smoke test.

Dev recovers a failed first create (`ROLLBACK_COMPLETE`) by deleting and creating the stack again; prod stops and asks for the owner (see [docs/technical.md](docs/technical.md)).

The `ApiBaseUrl` output of the root stack is the custom domain without a path: `https://api.over-engineered-simple-calculator.dev.nube-segura.com` in dev and `https://api.over-engineered-simple-calculator.nube-segura.com` in prod. The API answers under `/api/v1` and `/api/sls/v1` on that host; the smoke test checks the custom domain with an unauthenticated request (it must answer 401) and a preflight request (it must carry the CORS header). The certificate and host name records of the custom domain are owned by the shared-resources repository: deploy it first (see [docs/technical.md](docs/technical.md)).

#### Terraform
With `IAC_TOOL` set to `terraform`, the workflows deploy and destroy through `aws/scripts/tf_deploy.py`: one saved plan per Terragrunt unit, read by a guard and then applied. CI runs `terraform fmt`, `terragrunt hcl fmt`, the tag and state checks and `terraform validate` on every module, without credentials.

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

Everything is billed per use. The fixed cost is a few USD per month per environment (KMS key, CloudWatch alarms), plus point-in-time recovery, Contributor Insights and X-Ray in prod. To remove the dev environment use the workflow below or, by hand with the dev account credentials:

```bash
python aws/scripts/cfn_deploy.py destroy --env dev --mode plan      # lists the stacks, changes nothing
python aws/scripts/cfn_deploy.py destroy --env dev --mode destroy   # deletes the root stack and its nested stacks
```

Prod is never destroyed by the scripts or the workflows: the history table has deletion protection, and the stack has termination protection and stack policies.

## Destroying the dev environment

The manual workflow **Destroy DEV** (`.github/workflows/destroy-dev.yml`) tears down this repository's `dev` environment. The safety is inside the workflow:

1. Run it from the `develop` branch (Actions, Destroy DEV, Run workflow). The default mode is **plan**: it lists what would be destroyed and touches nothing.
2. Read the summary of the run. To destroy, run it again with mode **destroy** and type the name of this repository in `confirm`.
3. It destroys with the tool named in `IAC_TOOL`: the CloudFormation root stack with its nested stacks, or, per Terragrunt unit in reverse order, a saved destroy plan that is guarded and then applied. It stops when that tool owns nothing in `dev` or the other tool does.
4. It uses the `dev` GitHub environment and the dev AWS account only; the account is verified before anything runs. There is no destroy workflow for `prod`. After a destroy it checks that nothing of the repository is left; the retained versions of the dependency layer and the KMS key pending deletion (7 days) are listed as expected leftovers.

Teardown order across the repositories: the backends (`ecs`, `sls`) first, then the web page (`webpage`), then `shared-resources` (certificate and DNS of the API). The package objects in the artifacts bucket and the GitHub variables and secrets are not removed.

Notes: the history table of dev is deleted with its data (dev has no deletion protection and no point-in-time recovery).
