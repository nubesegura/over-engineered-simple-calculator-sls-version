# Layer with the Lambdas' third-party dependencies, built from the requirements with
# PINNED versions:
# - base: aws/src/requirements.txt (Powertools, boto3...) -> every Lambda
locals {
  env_vars  = read_terragrunt_config(find_in_parent_folders("env.hcl"))
  repo_root = get_repo_root()
}

terraform {
  source = "${local.repo_root}/aws/terraform/modules/lambda-layer"

  # Downloads the Linux arm64 / Python 3.14 wheels into aws/.build/layers/<name>
  before_hook "build_base" {
    commands = ["plan", "apply", "destroy"]
    execute  = ["python", "${local.repo_root}/aws/scripts/build_layer.py", "base", "aws/src/requirements.txt"]
  }
}

inputs = {
  layers = {
    base = {
      source_dir  = "${local.repo_root}/aws/.build/layers/base"
      description = "Pinned common dependencies (aws/src/requirements.txt)"
    }
  }
}
