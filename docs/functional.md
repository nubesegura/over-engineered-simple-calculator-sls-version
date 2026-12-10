# Functional description

A calculator exposed as a REST API. Signed-in users of the webpage perform arithmetic operations and read the history of their calculations.

## Capabilities

| Capability | Request | Result |
|------------|---------|--------|
| Calculate | `POST /api/v1/{add,sub,mul,div}` with JSON `{"a": <number>, "b": <number>}` | `calculation_id`, `operation`, `a`, `b` and `result` (operands and result as strings), plus `backend`: the string `sls`, the name of the backend that answered (it is a constant of this repository; history items do not carry it) |
| Read history | `GET /api/v1/history?limit=<n>&cursor=<cursor>` | Calculations newest first, with `next_cursor` when more pages exist |

The neutral prefix `/api/v1` is the one every backend of the calculator answers, so clients use a single address. The prefix `/api/sls/v1`, specific to this backend, is served too with identical behavior (same token, validation, errors and CORS answers).

The result of a calculation returns immediately. The history is recorded asynchronously, so a new calculation can appear in the history a few seconds later.

## Access

- Every method except the CORS preflight (`OPTIONS`) requires a Cognito **ID token** in the header `Authorization: Bearer <ID token>`. Access tokens are not accepted.
- Requests without a token, with an expired token, or with a token of another user pool or app client are answered with 401. When the Lambda rejects the claims, the body uses the standard error format with code `UNAUTHORIZED`.
- Malformed calculation bodies are rejected by the API with 400 and code `VALIDATION_ERROR`.
- Users, login and logout belong to the webpage repository; this API only validates the token.

## Alerts

Internal errors, failed alert deliveries, queue dead-letter messages, Lambda errors, API 5XX responses and table throttling notify the support email address by SNS.

See [README.md](../README.md) for usage examples and [architecture.md](architecture.md) for the components.
