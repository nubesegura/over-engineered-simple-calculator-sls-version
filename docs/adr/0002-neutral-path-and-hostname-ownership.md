# ADR 0002: Neutral path, host name record and certificate owned by the shared-resources repository

Status: Accepted

## Context

This backend becomes one of several interchangeable backends behind one API host name. Traffic is moved between them with weighted Route 53 records, which belong to the shared-resources repository. A simple alias record cannot coexist with weighted records, and one certificate must serve the host name whichever backend answers.

## Decision

- Serve the same routes under the neutral prefix `/api/v1` and keep `/api/sls/v1`. The prefixes are the list `base_paths`; integrations, authorizer, validation, errors and CORS are identical.
- Publish the target (regional domain name and hosted zone ID of the custom domain) in SSM parameters `/oecalc/<env>/api-backends/sls/dns-name` and `/oecalc/<env>/api-backends/sls/hosted-zone-id`, so the shared-resources repository builds its record without cross-state references.
- Use the certificate owned by the shared-resources repository, read from `/oecalc/<env>/api-certificate-arn`. This repository creates no certificate, validation record or expiry alarm of its own.
- Create no host name record here: the shared-resources repository owns the weighted records. Destroying this repository never deletes the host name, the certificate or the weights.

## Consequences

- The shared-resources repository must be applied first in each environment; the plan fails with a clear message otherwise.
- The only added resources are two standard SSM parameters.
- Moving traffic between backends is done by changing the weights in the shared-resources repository, with no change here.
