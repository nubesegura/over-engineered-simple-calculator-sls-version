# ADR 0001: Cognito authorizer replaces the API key

Status: Accepted (2026-10-04)

## Context

An API key identifies an application, not a user, and a shared key has to be stored, handed to every consumer and rotated. The webpage repository now owns a Cognito user pool and signs users in, so the API can identify callers.

## Decision

- Remove the API key, the usage plan, the usage plan key and the Secrets Manager secret from `modules/api-gateway`.
- Protect every method except the CORS preflight with a Cognito user pool authorizer, configured from the GitHub environment variable `COGNITO_USER_POOL_ID`. The pool is not created here.
- Accept only ID tokens. The Lambdas behind the API repeat the check on the claims (`token_use`, `aud` equal to `COGNITO_APP_CLIENT_ID`) so a token of another app client in the same pool is refused.
- Keep per-stage throttling; the per-key quota disappears with the usage plan.

## Consequences

- No shared secret to store or rotate; callers are individual users.
- The API and the webpage must be deployed in one coordinated window.
- The pool must be in the same region as the API; the plan fails otherwise.
