# Technical description

## Layout

| Path | Content |
|------|---------|
| `aws/src/calculator_core/` | Python code (hexagonal) for AWS: domain, use cases, adapters, entrypoints, tests |
| `aws/src/services/` | Lambda service handlers (`calc-add`, `calc-sub`, `calc-mul`, `calc-div`, `history-reader`, `history-writer`) |
| `aws/terraform/modules/` | Terraform modules: `api-gateway`, `lambda-service`, `lambda-layer`, `dynamodb-table`, `messaging`, `security`, `sqs-with-dlq` |
| `aws/terraform/environments/root.hcl` | Terragrunt root for AWS: provider, remote state, naming inputs, mandatory tags |
| `aws/terraform/environments/common/` | Unit templates shared by dev and prod |
| `aws/terraform/environments/<env>/env.hcl` | Environment-level configuration |
| `aws/terraform/environments/<env>/<region>/` | Regional Terragrunt units (`us-east-2`: `platform`, `services`, `edge`) |
| `aws/cloudformation/` | SAM template (`template.yaml`), `samconfig.toml` and parameter files |
| `aws/scripts/` | `package_lambda.py`, `build_layer.py`, `post_destroy_check.py` |
| `azure/src/calculator_core/` | Isolated Python code for Azure services (zero cross-cloud imports) |
| `azure/terraform/environments/` | Terragrunt hierarchy for Azure (Blob storage backend, CAF conventions) |
| `.github/workflows/` | `ci.yml`, `aws-ci.yml`, `azure-ci.yml`, `security-scan.yml`, `custom-rules-scan.yml`, `deploy.yml` (`IAC_TOOL` selector), `deploy-dev.yml`, `deploy-prod.yml`, `destroy-dev.yml` (manual) |
| `.github/dependabot.yml` | One weekly pull request (Monday) that groups the updates of the Python manifests, the GitHub Actions and the Terraform sources |
| `scripts/` | Builders of the diagrams and animations under `docs/`, with their tests |

## Authentication

- API Gateway validates the ID token with a Cognito user pool authorizer defined in the OpenAPI body (`modules/api-gateway/main.tf`). Every method except `OPTIONS` has `security = [{ cognito = [] }]`.
- The module input `cognito_user_pool_id` must look like `<region>_<alphanumeric>` and be in the deployment region; the plan fails otherwise. The module builds the pool ARN from the deployment region, the current account and the pool ID.
- Lambdas (`calc-*` and `history-reader`) read `COGNITO_APP_CLIENT_ID` and, in the API Gateway inbound adapter, require `token_use == "id"` and `aud == COGNITO_APP_CLIENT_ID` (`AuthenticationError`, code `UNAUTHORIZED`, HTTP 401). With `ENVIRONMENT=local` and no authorizer claims the check is skipped. Outside local the variable is required at start-up.
- The access log format records `$context.authorizer.claims.sub`.

## Configuration

| Variable | Where | Meaning |
|----------|-------|---------|
| `COGNITO_USER_POOL_ID`, `COGNITO_APP_CLIENT_ID` | GitHub environment variables, or `environments/<env>/secrets.yml` for local runs | Identifiers of the pool owned by the webpage repository |
| `ROUTE53_ZONE_ID` | GitHub environment variable | Hosted zone of the custom domain |
| `SUPPORT_EMAIL` | GitHub environment secret | Alert address |
| `ROLE_ARN`, `AWS_ACCOUNT_ID` | GitHub environment secrets | Deployment role and expected account |
| `AWS_REGION` | GitHub environment variable | Region of the deployment role session |

## Logs of the operation

Every inbound adapter writes structured JSON logs (`logging.getLogger(__name__)`, formatted by `configure_library_logging`). What is written, and what never is:

| Level | Message | When |
|---|---|---|
| INFO | `Request received: method=%s path=%s request_id=%s body=%r query=%r` | Every API request; body (base64 decoded) and query are cut at 2000 characters and written with `%r`, so newlines and control characters are escaped |
| INFO | `Response sent: status=%s body=%s` | Every API response, including 400, 401 and 500 |
| WARNING | `Request rejected: code=%s reason=%s received_body=%r received_query=%r` | Invalid input (not a number, unknown operation, division by zero, missing field, body too large) |
| INFO | `Request unauthorized: <code>` | Missing or invalid identity; no claims are logged |
| ERROR | `Internal error while processing request` (with stack trace) | Unexpected error; the client still receives the generic 500 |
| INFO | `Processing message %s: body=%r` | `history-writer`, before saving the record (also for poison messages); cut at 2000 characters like the API body |
| INFO | `Message %s outcome=stored|duplicate calculation_id=%s` | `history-writer`, result of the save |
| ERROR | `Message %s outcome=failed error=%r` (with stack trace) | `history-writer`; the message is still reported in `batchItemFailures` |

Never logged: request headers, the `Authorization` value, tokens and the claims of the authorizer (a test asserts it). The request body is logged (up to 2000 characters) and kept as long as the log group retention. The backend name is `BACKEND_NAME` in `config/settings.py` and reaches the API adapter by injection from the container (adapters do not import `config`). The outbound port `CalculationRepository.save()` returns `True` when the record was stored and `False` for a duplicate, so the writer can log `stored` or `duplicate`; this does not change the HTTP API.

## Delivery and CI

Pull requests to `develop` or `main` run `ci.yml`, which holds the repository checks and calls one quality gate per cloud, so each gate runs once per pull request.

| Workflow | Runs on | What it does |
|----------|---------|--------------|
| `ci.yml` | Pull requests to `develop` and `main`; called by the deploy workflows | Governance job: no sensitive file names are tracked, no tracked file matches `.gitignore`, the segregated architecture documents `docs/architecture-infrastructure.md` and `docs/architecture-security.md` exist, every directory listed in `.github/dependabot.yml` exists. Docs job: ruff and pytest of the diagram builders in `scripts/`. Then calls the two gates below |
| `aws-ci.yml` (AWS Quality Gate) | Called by `ci.yml`; push to `develop` and `main` that touches `aws/**`, `aws-*` or `deploy*.yml` workflows | Python job: lint, type check, import-linter (hexagonal layers), pytest with coverage of at least 85%. IaC job: `terraform fmt`, `terragrunt hcl fmt`, checks of the mandatory tags and of the remote state, `sam validate --lint` |
| `azure-ci.yml` (Azure Quality Gate) | Called by `ci.yml`; push to `develop` and `main` that touches `azure/**` or `azure-*` workflows | Python job as for AWS; IaC job: `terragrunt hcl fmt` and a check of the Blob remote state |
| `security-scan.yml` | Pull requests and pushes to `develop` and `main`, weekly, and by hand | Five jobs: template drift, `pip-audit`, Snyk Open Source, gitleaks and Dependabot coverage. The repository is public (`VISIBILITY: public`); Snyk runs on every event and only warns when `SNYK_TOKEN` is not set |
| `custom-rules-scan.yml` | Pull requests and pushes to `develop` and `main` | Scans `aws/` with the organization's custom Checkov controls of the target environment (`develop` is dev, `main` is prod), using the rules repository at a pinned commit. Pull requests from Dependabot or from forks are skipped because they receive no secrets |
| `deploy-dev.yml`, `deploy-prod.yml` | Push to `develop` or `main`, or by hand | Run `ci.yml`, then `deploy.yml` for the environment. On a push both jobs run only when the repository variable `DEPLOY_ON_PUSH` is `true`; a manual run always runs CI first and deploys only if it passes |
| `destroy-dev.yml` | By hand, from `develop` | Plans or destroys the dev environment (see the README) |

`deploy.yml`:

- Validates the required secrets and variables and that the branch matches the environment (`develop` deploys dev, `main` deploys prod).
- Assumes `ROLE_ARN` through OIDC and verifies that the account equals `AWS_ACCOUNT_ID`; when it does not, the message names no account id.
- With `IAC_TOOL=terraform` runs `terragrunt run --all plan` and `apply` in `aws/terraform/environments/<env>/us-east-2`; with `IAC_TOOL=cloudformation` runs `sam build` and `sam deploy --config-env <env>`.
- Runs a smoke test: `POST /add` without a token must return 401 on each served prefix (`/api/sls/v1` and `/api/v1`, from the output `api_base_urls`), retried up to 10 times to cover DNS propagation and first deployment.

Optional switch: when the repository variable `RUN_CI_ON_GITHUB` is `false`, the CI, cloud gate, custom rules scan and deploy jobs are skipped; unset or any other value runs them as described above.

By hand, see the "By hand" section of the [README](../README.md). Every workflow, job, step and scenario is shown as an interactive pipeline (open in a browser; works offline): [workflows-flow-animation.html](workflows-flow-animation.html).

## Operation notes

- Deploy the shared-resources and webpage repositories first (the latter creates the user pool), enter the two Cognito variables, then deploy this repository.
- Host name, certificate and published target: the API certificate and the host name records belong to the shared-resources repository. This module reads the certificate ARN from SSM `/oecalc/<env>/api-certificate-arn` (apply the shared-resources repository first) and publishes `/oecalc/<env>/api-backends/sls/dns-name` and `/oecalc/<env>/api-backends/sls/hosted-zone-id`. See [ADR 0002](adr/0002-neutral-path-and-hostname-ownership.md).
- Prefixes: `base_paths` in `aws/terraform/environments/common/api-gateway.hcl` (default `["/api/sls/v1", "/api/v1"]`); the output `api_base_url` keeps the first one.
- DLQ redrive: `aws sqs start-message-move-task --source-arn <DLQ ARN>` after fixing the cause.

Component details: [architecture.md](architecture.md). Decisions: [adr/](adr/).
