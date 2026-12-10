# ADR 0003: Multi-Cloud Isolated Roots and Multi-Region-Ready Hierarchy

Status: Accepted

## Context

The Over-Engineered Simple Calculator targets more than one cloud (AWS and Azure) and is laid out so that more regions can be added. A shared application tree would risk cross-cloud dependencies, a flat environment layout would force renames of the remote state when a region is added, and a single CI workflow would build every asset whatever changed.

## Decision

1. **Self-Contained Root Trees Per Cloud:**
   - Establish dedicated, isolated root directories: `aws/` and `azure/`.
   - Each cloud contains its own infrastructure (`terraform/`), packaging scripts (`scripts/`), and application source code (`src/`).

2. **Application Code Isolation:**
   - Duplicate `calculator_core` independently under `aws/src/calculator_core/` and `azure/src/calculator_core/`.
   - Zero shared code or cross-cloud imports. Domain logic, use cases, and pure hexagonal ports remain identical in behavior but completely decoupled in packaging and virtual environments.

3. **Multi-Region-Ready Terragrunt Layout:**
   - Restructure `aws/terraform/environments/<env>/` into `_global/` (for environment-wide IAM and DNS) and `<region>/` (active primary region: `us-east-2/`).
   - Regional units read region settings dynamically from `<region>/region.hcl`.
   - S3 remote state keys include the regional path: `.../aws/terraform/environments/<env>/<region>/<group>/<unit>/terraform.tfstate`.
   - Only the primary region (`us-east-2`) has resources.

4. **CloudFormation (SAM) Twin & Mutual Exclusion:**
   - Provide an AWS SAM template in `aws/cloudformation/template.yaml` with parameters for `dev-us-east-2` and `prod-us-east-2`.
   - Enforce mutual exclusion in `.github/workflows/deploy.yml` via the `IAC_TOOL` variable (`terraform` vs `cloudformation`). Missing or invalid values halt the pipeline immediately.

5. **One CI Workflow per Cloud:**
   - `.github/workflows/aws-ci.yml`: Quality gate for `aws/`; called by `ci.yml` on pull requests and run on pushes that change `aws/**`.
   - `.github/workflows/azure-ci.yml`: Quality gate for `azure/`; called by `ci.yml` on pull requests and run on pushes that change `azure/**`.
   - `.github/workflows/ci.yml`: Serves as the top-level repository governance gate and calls both cloud gates on pull requests.

6. **Segregated Architectural Diagrams:**
   - Infrastructure topology lives strictly in `docs/architecture-infrastructure.md`.
   - Security trust boundaries, IAM policies, and encryption boundaries live strictly in `docs/architecture-security.md`.

## Consequences

- Zero risk of cross-cloud dependency pollution.
- Adding a new AWS or Azure region requires only creating `<region>/region.hcl` and instantiating shared units from `common/`.
- Each cloud has its own quality gate, so a failure points to one cloud.
- External contracts (`/api/v1/`, `"backend": "sls"`, and SSM parameters) are the same for every backend.
