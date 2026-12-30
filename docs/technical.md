# Technical description

## Layout

| Path | Content |
|------|---------|
| `aws/src/calculator_core/` | Python code (hexagonal) for AWS: domain, use cases, adapters, entrypoints, tests |
| `aws/src/services/` | Lambda service handlers (`calc-add`, `calc-sub`, `calc-mul`, `calc-div`, `history-reader`, `history-writer`) |
| `aws/cloudformation/templates/root.yaml` | Root stack: parameters, rules, the four nested stacks and the outputs |
| `aws/cloudformation/templates/nested/` | `security.yaml` (KMS key and alias), `messaging.yaml` (event bus, archive, topic, queues, rules), `data.yaml` (history table), `app.yaml` (SAM transform: layer, API, functions, roles, log groups, alarms, custom domain, published target) |
| `aws/cloudformation/templates/stacks.json` | Stack registry: stack names, nested stack order, artifacts bucket SSM name and prefix, certificate SSM names, web ACL SSM name, old-layout stack names, prod stack policy files |
| `aws/cloudformation/templates/stack-policy-*-prod.json` | Prod stack policies of the root stack, `DataStack` and `SecurityStack` |
| `aws/cloudformation/parameters/<env>-us-east-2.json` | Static parameters and the five stack tags of each environment |
| `aws/cloudformation/samconfig.toml` | SAM CLI build, validate and package settings per environment (there is no deploy section) |
| `aws/scripts/` | Deploy tooling: `cfn_build.py`, `cfn_params.py`, `cfn_package.py`, `cfn_guard.py`, `cfn_deploy.py`, `front_checks.py`, `smoke_test.py`, `post_destroy_check.py`, `iac_common.py`, `guard_allowlist.json`, `package_lambda.py`, `build_layer.py`; tests in `aws/scripts/tests/` |
| `aws/scripts/locks/` | Hash-locked installs: `*.in` (top-level pins) and the generated `requirements-runtime.txt`, `requirements-sam.txt`, `requirements-cfn.txt`, `requirements-checkov.txt` |
| `aws/terraform/` | Terraform components and Terragrunt hierarchy (the blocks come from `nubesegura-terraform-modules` at a release recorded in `block-pins.txt`, checked by `aws/scripts/block_pins.py`); deployed by the workflows when `IAC_TOOL` is `terraform` (see [ADR 0005](adr/0005-cloudformation-only-root-and-nested-stacks.md) and the [resource mapping](iac-resource-mapping.md)) |
| `azure/src/calculator_core/` | Isolated Python code for Azure services (zero cross-cloud imports) |
| `azure/terraform/environments/` | Terragrunt hierarchy for Azure (Blob storage backend, CAF conventions) |
| `.github/workflows/` | `ci.yml`, `aws-ci.yml`, `azure-ci.yml`, `security-scan.yml`, `custom-rules-scan.yml`, `deploy.yml` (reusable), `deploy-dev.yml`, `deploy-prod.yml`, `destroy-dev.yml` (manual) |
| `.github/actions/` | `front-checks` (branch, configuration, OIDC, account and read-only checks shared by deploy and destroy), `setup-iac` (Terraform and Terragrunt for the offline validation and the Terraform path) |
| `.github/dependabot.yml` | One weekly pull request (Monday) that groups the updates of the Python manifests, the GitHub Actions and the Terraform sources |
| `scripts/` | Builders of the diagrams and animations under `docs/`, with their tests |

## Authentication

- API Gateway validates the ID token with a Cognito user pool authorizer defined in the API body of `aws/cloudformation/templates/nested/app.yaml`. Every method except `OPTIONS` requires it.
- The parameter `CognitoUserPoolId` (letters, digits, `_` and `-`) is required: the workflow and the build refuse an empty value. The template builds the pool ARN from the deployment region, the account and the pool ID.
- Lambdas (`calc-*` and `history-reader`) read `COGNITO_APP_CLIENT_ID` and, in the API Gateway inbound adapter, require `token_use == "id"` and `aud == COGNITO_APP_CLIENT_ID` (`AuthenticationError`, code `UNAUTHORIZED`, HTTP 401). With `ENVIRONMENT=local` and no authorizer claims the check is skipped. Outside local the variable is required at start-up.
- The access log format records `$context.authorizer.claims.sub`.

## Configuration

| Variable | Where | Meaning |
|----------|-------|---------|
| `COGNITO_USER_POOL_ID`, `COGNITO_APP_CLIENT_ID` | GitHub environment variables; environment variables for a manual run | Identifiers of the pool owned by the webpage repository |
| `SUPPORT_EMAIL` | GitHub environment secret; environment variable for a manual run | Alert address |
| `ROLE_ARN`, `AWS_ACCOUNT_ID` | GitHub environment secrets | Deployment role and expected account (the deploy fails when the assumed role belongs to another account) |
| `AWS_REGION` | GitHub environment variable | Region of the role session; must be `us-east-2` |
| `IAC_TOOL` | GitHub environment variable (optional) | `cloudformation` (default when unset) or `terraform`, for `dev` and `prod`; any other value stops the deploy and destroy workflows in their first step |
| `DEPLOY_ON_PUSH` | Repository variable | `true` makes a push to `develop` or `main` deploy; a manual run always deploys |
| `RUN_CI_ON_GITHUB` | Repository variable (temporary) | `false` skips the CI jobs started by pushes and pull requests |
| `SKIP_SNYK` | Repository variable (optional) | `false` turns on the Snyk Open Source job of the security scan; unset or any other value skips it |
| `PROD_NESTED_POLICY_REHEARSAL` | `prod` environment variable | `passed` after the dev rehearsal of the nested stack policies; prod refuses to run CloudFormation otherwise |
| `PROD_TF_GUARD_REHEARSAL` | `prod` environment variable | `passed:<digest>:<commit>`, printed by the dev rehearsal of the plan guard; prod refuses to run Terraform otherwise |

Run-time values that are not static (`SUPPORT_EMAIL`, the two Cognito values and, in prod, the regional web ACL ARN read from SSM) are masked in the logs before use and never printed. The static values and the stack tags are in `aws/cloudformation/parameters/<env>-us-east-2.json`.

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
| `ci.yml` | Pull requests to `develop` and `main`; called by the deploy workflows | Governance job: no sensitive file names are tracked, no tracked file matches `.gitignore`, the segregated architecture documents `docs/architecture-infrastructure.md` and `docs/architecture-security.md` exist, every directory listed in `.github/dependabot.yml` exists. A no-identifiers check (`scripts/ci/no_identifiers.sh`: no account id and no ARN with an account in `aws/cloudformation`, `.github/workflows` and `docs`). Workflows job: `actionlint` with shellcheck (pinned release, checked against a SHA-256). Docs job: ruff and pytest of the diagram builders in `scripts/`. Then calls the two gates below |
| `aws-ci.yml` (AWS Quality Gate) | Called by `ci.yml` (pull requests and the deploy workflows) and by hand; it has no push trigger | Four jobs. Python: lint, type check, import-linter (hexagonal layers), pytest with coverage of at least 85%. IaC (offline Terraform validation): `terraform fmt`, `terragrunt hcl fmt`, checks of the mandatory tags and of the remote state, the block source pins, `terraform validate` of every module. CloudFormation: `cfn-lint`, `sam validate --lint` on the root and each nested template, Checkov, the offline build and `sam build` of the built root. Scripts: ruff, mypy (strict) and pytest of `aws/scripts` with coverage of at least 85%; its tests include the template control tests, the wiring tests and the workflow tests |
| `azure-ci.yml` (Azure Quality Gate) | Called by `ci.yml`; push to `develop` and `main` that touches `azure/**` or `azure-*` workflows | Python job as for AWS; IaC job: `terragrunt hcl fmt` and a check of the Blob remote state |
| `security-scan.yml` | Pull requests and pushes to `develop` and `main`, weekly, and by hand | Five jobs: template drift, `pip-audit`, Snyk Open Source, gitleaks and Dependabot coverage. Snyk is opt-in: it runs after `pip-audit` passes and only when the repository variable `SKIP_SNYK` is `false` (unset means skip); it only warns when `SNYK_TOKEN` is not set |
| `custom-rules-scan.yml` | Pull requests and pushes to `develop` and `main` | Scans `aws/` with the organization's custom Checkov controls of the target environment (`develop` is dev, `main` is prod), using the newest version (`main`) of the rules repository. Pull requests from Dependabot or from forks are skipped because they receive no secrets |
| `deploy-dev.yml`, `deploy-prod.yml` | Push to `develop` or `main`, or by hand | Run `ci.yml`, then `deploy.yml` for the environment. On a push both jobs run only when the repository variable `DEPLOY_ON_PUSH` is `true`; a manual run always runs CI first and deploys only if it passes |
| `destroy-dev.yml` | By hand, from `develop` | Plans or destroys the dev environment with the tool named in `IAC_TOOL`: the root stack and its nested stacks, or the Terragrunt units in reverse order; after a destroy it checks for leftovers (see the README) |

`deploy.yml` (reusable; input `environment`, and `mode` `deploy` or, for dev only, `review-only`), in this order:

The numbered steps are those of the CloudFormation path (the default).

1. Rejects an `IAC_TOOL` other than `cloudformation` or `terraform` and a mode that does not exist, before any credential.
2. Prod only: refuses to run unless `PROD_NESTED_POLICY_REHEARSAL` is `passed` (see "Operation notes").
3. Checks that the two Cognito variables are set.
4. Installs the script dependencies and SAM CLI from the hash-locked files (`--require-hashes`), then runs `cfn_build.py` (function packages, layer, built templates), all before any AWS credential exists.
5. Front checks (`.github/actions/front-checks`): branch matches the environment (`develop` is dev, `main` is prod), the configuration names exist, `AWS_REGION` is `us-east-2`, `ROLE_ARN` is assumed through OIDC for one hour, the account equals `AWS_ACCOUNT_ID` (the message names no id), and `front_checks.py` verifies read-only that the permissions boundary policy exists, that no stack of the old layout (`legacyStacks` in `stacks.json`) exists and that the artifacts bucket named by SSM resolves to this account and Region. Each failure names the next step.
6. `cfn_deploy.py deploy`: certificate parameter check, parameters and tags, `sam build` and `sam package`, one root change set with the nested change sets, guard, integrity check of the nested templates (each nested template CloudFormation holds equals the packaged one), execution of the root change set, post-deploy steps. Mode `review-only` deletes the change set after these two checks.
7. Smoke test (`smoke_test.py`, through the custom domain with `--connect-to` the regional endpoint): an unauthenticated `POST` must answer exactly 401 (403 and TLS errors fail with their meaning) and an `OPTIONS` without token must answer 2xx with the CORS header; 10 tries, 15 seconds apart, to cover first-deployment delays.
8. Dev only: `cfn_deploy.py check-nested-policy --env dev`, the rehearsal of the prod nested stack policies.

Before the deployment, `tf_coexistence.py` (both paths) stops the run when the other tool owns the environment, or on a push when the selected tool does not own it yet.

With `IAC_TOOL` set to `terraform`, the steps after the Cognito check are: block pin check, guard gate (`tf_deploy.py gate`; prod needs `PROD_TF_GUARD_REHEARSAL`), package build, front checks including the state bucket, coexistence check, package upload, then `tf_deploy.py deploy` (per unit: saved plan, guard, apply; `review-only` applies nothing), post-deploy checks, the same smoke test and, in dev, `tf_deploy.py rehearse`.

Both deploy workflows share the concurrency group of the environment (`iac-<env>`, never cancelled), and so does `destroy-dev.yml`.

Guard (`cfn_guard.py`, `guard_allowlist.json`): `Add` is allowed; `Modify` only without replacement; any `Remove`, `Import`, `Dynamic`, `Conditional` or replacement refuses the whole root change set, and so does a missing or unknown field. The closed exception list applies to `AppStack` only: a `Remove` paired with an `Add` of the same type and id prefix for the layer version, the API deployment and the function versions (their ids carry a content hash), and the replacement of the web ACL association. Anything else is left to the owner.

Post-deploy steps of `cfn_deploy.py`:

- Prod: termination protection on the root, the root stack policy, then the nested stack policies on `DataStack` (denies replacement and deletion of `HistoryTable`) and `SecurityStack` (the key and its alias), each read back and compared; a refusal, an empty read-back or a mismatch fails the job. Dev has no stack policy so it stays destroyable.
- Both environments: for every function, the `live` alias must equal `$LATEST` on environment, tracing, layers, timeout, handler, memory, runtime, architecture and logging; the error names the function and the field.
- Prod: the stage must carry exactly the web ACL named by `WebAclArn`, or none when it is empty; the summary says "WAF associated" or "no WAF".
- The job summary lists action, logical id, type and replacement of every change, never an identifier.

Optional switch `RUN_CI_ON_GITHUB`:

- When it is `false`, the CI, cloud gate, custom rules scan and deploy jobs started by a push or a pull request are skipped (a skipped job counts as passed). Unset or any other value runs them as described above.
- A push to `develop` or `main` deploys only when the switch is not `false` and `DEPLOY_ON_PUSH` is `true`.
- A run started by hand (Deploy DEV, Deploy PROD) runs CI and then deploys whatever the switch holds, and the CI it calls does not skip its jobs.
- `security-scan.yml` keeps running in every case; the switch does not affect it.

By hand, see the "By hand" section of the [README](../README.md). Every workflow, job, step and scenario is shown as an interactive pipeline (open in a browser; works offline): [workflows-flow-animation.html](workflows-flow-animation.html).

## Operation notes

- Deploy the shared-resources and webpage repositories first (the latter creates the user pool), enter the two Cognito variables, then deploy this repository.
- Host name, certificate and published target: the API certificate and the host name records belong to the shared-resources repository. The root stack reads the certificate ARN from SSM `/oecalc/<env>/api-certificate-arn` (apply the shared-resources repository first; the deploy stops with that instruction when it is missing) and publishes `/oecalc/<env>/api-backends/sls/dns-name` and `/oecalc/<env>/api-backends/sls/hosted-zone-id`. See [ADR 0002](adr/0002-neutral-path-and-hostname-ownership.md).
- Prefixes: the API serves `/api/sls/v1` and `/api/v1` (paths of the API body in `aws/cloudformation/templates/nested/app.yaml`); the root output `ApiBaseUrl` is the custom domain without a path (`https://<api host name>`); the prefixes are appended by the clients. The default `execute-api` endpoint is disabled, so the custom domain is the only way in.
- Dependencies of a first deploy (checked by the front checks): the account baseline (permissions boundary), the add-ons (artifacts bucket published in SSM `/addons/org/sam-artifacts/bucket-name`) and the shared-resources repository (API certificate). The API Gateway account CloudWatch role also comes from the account baseline; this repository does not create it.
- Prod web ACL: the stack creates none. When the add-ons publish a regional web ACL and its SSM name is recorded in `webAclArnParameter` of `stacks.json`, the ARN is read at deploy time and associated to the stage; until then prod runs without one and the summary says so. Run a dev review-only deploy first when the ARN changes: the association is replaced in place (allowed by the guard); after the execution the web ACL check must pass, and if the stage is left without the ACL, the owner restores it with an authorized `associate-web-acl` using the ARN of the stack parameter and confirms it with a drift detection. Removing the association is refused by the guard.
- `live` alias check: it runs after the change set was executed, so the stack is consistent and only the alias is stale when it fails. A new deploy fixes it only if a new version is published. If the configuration digest (`DIGEST_PARAMETERS` and `DIGEST_VARIABLES` in `cfn_build.py`) missed the changed value, add the value to those inputs and deploy again; never move the alias by hand.
- Failed first create in prod: when the create rolls back after `DataStack` was created, the protected table stops the rollback (`ROLLBACK_FAILED`). The job fails and stops; the pipeline never deletes a prod stack. The owner reads the stack events (read-only), fixes the cause and, with an authorized write, removes the stuck stack by hand (the table deletion protection must be switched off first, which is safe only because a first create holds no data), then runs the deploy again. These steps are not rehearsed.
- Partition and Region: the stacks and scripts are fixed to the `aws` partition and `us-east-2` (accepted decision; `front_checks.py` and the front checks action reject any other `AWS_REGION`). If another Region or partition is ever needed, change together: the `Region` and `AWS_REGION` values in `aws/cloudformation/parameters/*.json` and `samconfig.toml`, the `us-east-2` literals in `aws/scripts` and the workflows (`--regions` of cfn-lint, `sam validate`), the `arn:aws:` prefixes in the templates (use `${AWS::Partition}`), the service principals and endpoints that differ by partition, and the GitHub environment variable `AWS_REGION`; then re-run the offline checks and a dev review-only deploy.
- Prod gate (manual evidence): a dev deploy ends with `python aws/scripts/cfn_deploy.py check-nested-policy --env dev` (prod nested stack policies set, read back, allow-all restored). After a passing dev run, the owner sets the `prod` environment variable `PROD_NESTED_POLICY_REHEARSAL` to `passed`; `deploy.yml` refuses a prod run before any credential step unless it holds that value. The workflows never write the variable. If the nested stack policies change, reset the variable to empty and repeat the dev run. The variable is not bound to a commit or to the hashes of the policy JSON files, and the dev check only proves that the API accepts the policies, not how they behave during an update. Reset it to empty whenever `stack-policy-*-prod.json` or `prodStackPolicies` in `stacks.json` change.
- Function roles: each function has its own role `iamr-<region code>-oecalc-<service>-<env>` with the account permissions boundary and one inline policy limited to its log group, EventBridge `PutEvents` on the bus and, per function, the queue (writer), the table (writer, reader) and the key with `kms:ViaService`; X-Ray write permission only where tracing is on (prod). The roles have names, so the deploy needs `CAPABILITY_NAMED_IAM`; a role rename is a replacement and the guard refuses it.
- Hash-locked installs: every tool installed by CI or by a deploy uses `--require-hashes` with a file generated by `uv pip compile --generate-hashes` from the matching `.in` file in `aws/scripts/locks`. Update a pin in the `.in` file, regenerate the lock, and re-test the templates when `cfn-lint` changes (it is held at the version in `cfn.in` because a newer one rejects a SAM global setting of the app template). Dependabot watches the folder.
- DLQ redrive: `aws sqs start-message-move-task --source-arn <DLQ ARN>` after fixing the cause.

Component details: [architecture.md](architecture.md). Decisions: [adr/](adr/).

## Deploy role permissions by service

The deploy role is created by the account baseline: it has the managed power-user permissions, and role writes only with the permissions boundary attached. The stack needs, by service (this list is what the first-deploy preflight checks against the baseline):

| Service | Needed for |
|---|---|
| CloudFormation | Change sets with nested change sets and the Serverless transform, create, update and delete of stacks, `GetTemplate`, `ListStackResources`, `SetStackPolicy` and `GetStackPolicy` on the root and on `DataStack` and `SecurityStack`, `UpdateTerminationProtection`; capabilities `CAPABILITY_IAM`, `CAPABILITY_NAMED_IAM` and `CAPABILITY_AUTO_EXPAND` |
| IAM | The six function roles: `CreateRole`, `PutRolePolicy`, `DeleteRolePolicy` only with the boundary; reads, `TagRole`, `UpdateAssumeRolePolicy`, `PassRole`, `DeleteRole`; no managed policy is attached |
| KMS | Key and alias: create, key policy, rotation, tags, alias, scheduled deletion; `CreateGrant` for the table and the queues |
| Lambda | Layer versions, functions, versions, aliases, permissions, event source mapping, tags; `GetFunctionConfiguration` for the alias check |
| API Gateway | REST API, deployment, stage settings, custom domain and base path mapping, `DisableExecuteApiEndpoint`, tags; not the account setting |
| WAFv2 | Prod only, when `WebAclArn` is set: `AssociateWebACL`, `DisassociateWebACL`, `GetWebACLForResource`, `GetWebACL`, and `apigateway:SetWebACL`. No web ACL, logging or backup permission is needed |
| DynamoDB | Table with key, point-in-time recovery, deletion protection and Contributor Insights |
| SQS, SNS, EventBridge | Queues and policies, topic, policy and email subscription, bus, bus policy, archive, rules |
| CloudWatch, Logs | Alarms; log groups with retention and tags |
| SSM | Read the certificate, artifacts bucket and web ACL names; write the two published target parameters |
| S3 | Put and get objects under the prefix of this repository in the artifacts bucket |
| STS, Resource Groups Tagging | Account check; the leftovers check after a destroy |

## Confirmed at the first dev deployment

These facts come from the templates, scripts and offline tests, and are confirmed by the first dev deployment (and revisited afterwards):

- The SAM transform inside `AppStack` is accepted in a change set with nested change sets, and the nested template integrity check passes.
- The account baseline accepts the function roles (names, boundary, inline policies) and the nested stack policies; the dev rehearsal `check-nested-policy --env dev` passes.
- The API Gateway account role of the baseline lets the stage create with access and execution logging.
- The `live` alias check passes for the six functions and the smoke test passes through the custom domain.
- The artifacts bucket, certificate parameter and permissions boundary of each account exist (front checks).

## Not yet verified

- Destroy of dev: only the plan mode of `destroy-dev.yml` has been run. The destroy mode and the leftovers check (`post_destroy_check.py`) have not been run against a real stack, so the expected residues (retained layer versions and the key pending deletion) are not confirmed.
- Prod deployment: the authenticated path (a calculation through the queue to the table) and the propagation of the stack tags to each resource type were not exercised after the prod deployment.

## Operating limits and review dates

- Web ACL: no regional web ACL is associated with the API in either environment. The association code is inactive until the SSM name of a web ACL published by the account add-ons is recorded in `webAclArnParameter`. Review by 2027-03-31.
- Account trail: these accounts have no CloudTrail trail of their own in the Region; creating one belongs to the account baseline.
- CI on push: `ci.yml` runs on pull requests and as the first job of the deploy workflows, not on a plain push. A push or merge to `develop` or `main` runs the security scan and the custom rules scan (and the Azure gate for Azure paths) only; the quality gates run on the pull request.
- Pinned CI tools: the transitive vulnerabilities of the hash-locked tool environments that cannot be fixed within the top-level pins are accepted for now; Dependabot watches `aws/scripts/locks`. Review by 2027-03-31.
- Workflow dispatch inputs (Checkov rule CKV_GHA_7) are kept on `deploy-dev.yml` and `destroy-dev.yml` with a recorded skip. Review by 2027-03-31.
