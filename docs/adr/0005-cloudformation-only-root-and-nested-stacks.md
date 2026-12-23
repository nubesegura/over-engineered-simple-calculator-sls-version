# ADR 0005: CloudFormation only, one root stack with nested stacks

Status: Accepted (supersedes [ADR 0004](0004-dual-iac-terraform-and-cloudformation.md))

Update 2026-12-23: the deploy and destroy workflows accept `IAC_TOOL` = `terraform` again (deploy: `dev` and `prod`; destroy: `dev`), and CloudFormation remains the default when it is unset. The statements below about Terraform not being deployed record the decision as taken and no longer describe the workflows.

## Context

[ADR 0004](0004-dual-iac-terraform-and-cloudformation.md) kept two deployable implementations of the AWS backend, selected per environment by `IAC_TOOL`. The CloudFormation path was a single SAM template, deployed with `sam deploy`, with no review step between the change and its execution, no protection of the data resources in prod and no checks beyond `sam validate`. The sibling web page repository deploys with a root stack and nested stacks through a reviewed change set. Maintaining two deployable paths doubled the review effort.

## Decision

- CloudFormation is the only deploy path. `IAC_TOOL` defaults to `cloudformation`; the deploy and destroy workflows stop in their first step for any other value. The Terraform and Terragrunt tree stays in the repository and is validated offline in CI (format, tag and state checks, `terraform validate`); no workflow deploys it.
- One root stack per environment (`stk-<region code>-oecalc-sls-<env>`) whose only resources are four nested stacks, in deploy order: `SecurityStack` (KMS key and alias), `MessagingStack` (event bus, archive, topic, queues, rules, DLQ alarms), `DataStack` (history table and throttle alarms) and `AppStack` (layer, API, functions, roles, log groups, alarms, custom domain, published target). Values pass between nested stacks as parameters set in the root template; there are no exports.
- The deploy script (`aws/scripts/cfn_deploy.py`) creates one change set for the whole tree, checks that each nested template CloudFormation holds matches the packaged one, runs a guard that refuses replacements and removals (a short closed list of generated resources in `AppStack` is allowed) and executes the root change set only. The dev mode `review-only` stops after the guard.
- Each function has its own IAM role with an inline policy and the account permissions boundary; there are no managed policy attachments.
- Prod is protected in layers: the guard, a root stack policy, nested stack policies on `DataStack` (the history table) and `SecurityStack` (the key and its alias), termination protection and the stack parameter rules that force table deletion protection, point-in-time recovery, tracing and a 30-day key deletion window. Prod is never destroyed by a workflow.
- Resources that belong to the account baseline, the add-ons or the shared-resources repository are consumed, not created here: the permissions boundary, the deploy role, the artifacts bucket, the API certificate and host name records, the Cognito pool and the API Gateway account role. The prod web ACL is optional: when the add-ons publish a regional web ACL, its ARN is associated to the stage.
- Deploy tool installs are hash-locked (`aws/scripts/locks`).

## Consequences

- An infrastructure change that must be deployed is made in the CloudFormation templates. The Terraform tree is not kept in step with them and is not a deploy option.
- A change that would replace or remove a resource in the tree is refused by the guard and needs a planned migration by the owner.
- The history table and the key of prod cannot be replaced or removed through the pipeline by design.
- Every deployment needs the packaging bucket, the permissions boundary and the API certificate of the account to exist; the front checks stop the run with the next step when one is missing.
