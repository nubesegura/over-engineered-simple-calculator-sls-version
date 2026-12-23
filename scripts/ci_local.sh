#!/usr/bin/env bash
# Commands of the AWS CI jobs, shared by .github/workflows/aws-ci.yml and local runs, so the two cannot drift.
# Usage (from anywhere, Linux): bash scripts/ci_local.sh <job>
#   scripts              ruff, ruff format check, mypy and pytest of aws/scripts (needs requirements-dev.txt installed)
#   terraform            every terraform-* job below, in order
#   terraform-pins       every block source is a shared block at a release recorded in block-pins.txt (reads GitHub)
#   terraform-fmt        terraform fmt -check and terragrunt hcl fmt --check
#   terraform-validate   init -backend=false and validate of every module and of the 10 units (mocks)
#   terraform-test       terraform test of every module
#   terraform-root       mandatory tags and S3 remote state (with use_lockfile) in root.hcl; REPO_NAME overrides the repo name
# No AWS credentials are read or needed. Terraform and Terragrunt come from PATH (the workflow installs the pinned
# versions with .github/actions/setup-iac). TF_PLUGIN_CACHE_DIR may point to a shared provider cache.
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
tf_root="$repo/aws/terraform"
scratch=""

cleanup() {
  if [ -n "$scratch" ]; then
    rm -rf "$scratch"
  fi
}
trap cleanup EXIT

make_scratch() {
  cleanup
  scratch="$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/ci-local.XXXXXX")"
  if [ -z "${TF_PLUGIN_CACHE_DIR:-}" ]; then
    export TF_PLUGIN_CACHE_DIR="$scratch/plugin-cache"
  fi
  mkdir -p "$TF_PLUGIN_CACHE_DIR"
}

# Modules are copied without .terraform and lock files, so the working tree stays untouched and the
# blocks are downloaded from the shared repository at the release named in each source.
copy_modules() {
  mkdir -p "$scratch/modules"
  tar -C "$tf_root/modules" --exclude=.terraform --exclude=.terraform.lock.hcl -cf - . | tar -C "$scratch/modules" -xf -
}

module_dirs() {
  local dir
  for dir in "$scratch"/modules/components/*/; do
    echo "${dir%/}"
  done
}

job_scripts() {
  cd "$repo/aws/scripts"
  ruff check .
  ruff format --check .
  mypy .
  pytest
}

job_terraform_pins() {
  (cd "$repo" && python3 aws/scripts/block_pins.py)
}

job_terraform_fmt() {
  terraform fmt -check -recursive "$tf_root"
  (cd "$tf_root/environments" && terragrunt hcl fmt --check)
}

job_terraform_validate() {
  make_scratch
  copy_modules
  local dir
  for dir in $(module_dirs); do
    echo "Validating module ${dir#"$scratch"/modules/}"
    terraform -chdir="$dir" init -backend=false -input=false -no-color >/dev/null
    terraform -chdir="$dir" validate -no-color
  done

  # Units: offline, no backend, mocks for dependency outputs; the values below are placeholders, not real ones.
  local before after unit
  before="$(find "$tf_root/environments" -name .terraform.lock.hcl -exec sha256sum {} + | sort -k2)"
  export TF_CLI_ARGS_init=-backend=false TG_ALLOW_MOCKS=true TG_DOWNLOAD_DIR="$scratch/tg-download"
  export TG_STATE_BUCKET=ci-offline-bucket AWS_ACCOUNT_ID=000000000000
  export COGNITO_USER_POOL_ID=us-east-2_example COGNITO_APP_CLIENT_ID=exampleclientid
  for unit in $(find "$tf_root/environments" -name terragrunt.hcl -printf '%h\n' | sort); do
    echo "Validating unit ${unit#"$tf_root"/environments/}"
    (cd "$unit" && terragrunt run --non-interactive --experiment=optional-dependency-outputs \
      --no-dependency-outputs -- validate -no-color)
  done
  after="$(find "$tf_root/environments" -name .terraform.lock.hcl -exec sha256sum {} + | sort -k2)"
  if [ "$before" != "$after" ]; then
    echo "::error::A unit validation changed a committed .terraform.lock.hcl"
    exit 1
  fi
}

job_terraform_root() {
  local root="$tf_root/environments/root.hcl" key
  local name="${REPO_NAME:-$(basename "$repo")}"
  for key in team-owner project-name app-name repo-name env-type; do
    if ! grep -qE "^\s*\"$key\"\s*=" "$root"; then
      echo "::error file=aws/terraform/environments/root.hcl::Mandatory tag '$key' is missing from mandatory_tags"
      return 1
    fi
  done
  if ! grep -qE "\"repo-name\"\s*=\s*\"$name\"" "$root"; then
    echo "::error file=aws/terraform/environments/root.hcl::Tag 'repo-name' does not match the repository name ($name)"
    return 1
  fi
  if ! grep -qE 'backend\s+"s3"' "$root" || ! grep -qE 'use_lockfile\s*=\s*true' "$root"; then
    echo "::error file=aws/terraform/environments/root.hcl::The S3 remote_state backend or use_lockfile = true is missing"
    return 1
  fi
  echo "Mandatory tags present (repo-name = $name); S3 remote state with use_lockfile configured"
}

job_terraform_test() {
  make_scratch
  copy_modules
  local dir
  for dir in $(module_dirs); do
    echo "Testing module ${dir#"$scratch"/modules/}"
    terraform -chdir="$dir" init -backend=false -input=false -no-color >/dev/null
    terraform -chdir="$dir" test -no-color
  done
}

job="${1:-}"
case "$job" in
  scripts) job_scripts ;;
  terraform-pins) job_terraform_pins ;;
  terraform-fmt) job_terraform_fmt ;;
  terraform-validate) job_terraform_validate ;;
  terraform-test) job_terraform_test ;;
  terraform-root) job_terraform_root ;;
  terraform)
    job_terraform_pins
    job_terraform_fmt
    job_terraform_root
    job_terraform_validate
    job_terraform_test
    ;;
  *)
    echo "Usage: bash scripts/ci_local.sh scripts|terraform|terraform-pins|terraform-fmt|terraform-validate|terraform-test|terraform-root" >&2
    exit 2
    ;;
esac
