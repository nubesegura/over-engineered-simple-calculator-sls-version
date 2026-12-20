# Row L1: layer name, description, runtime, architecture and retention equal the CloudFormation layer; the code
# is a reference to a stored object.
mock_provider "aws" {}

variables {
  context       = "demo"
  region_code   = "useast2"
  env_type      = "dev"
  descriptor    = "base"
  description   = "Pinned common dependencies"
  runtimes      = ["python3.14"]
  architectures = ["arm64"]
  artifact = {
    bucket     = "example-artifacts"
    key        = "example/dev/terraform/layer-base-0123456789abcdef.zip"
    sha256_b64 = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
  }
}

run "layer_equals_cloudformation" {
  command = plan

  assert {
    condition     = aws_lambda_layer_version.this.layer_name == "lyr-useast2-demo-base-dev"
    error_message = "L1: name by formula"
  }
  assert {
    condition     = aws_lambda_layer_version.this.description == "Pinned common dependencies"
    error_message = "L1: description of the template, no requirements suffix"
  }
  assert {
    condition     = aws_lambda_layer_version.this.skip_destroy == true
    error_message = "L1: old versions are retained (skip_destroy)"
  }
  assert {
    condition     = aws_lambda_layer_version.this.compatible_runtimes == toset(["python3.14"]) && aws_lambda_layer_version.this.compatible_architectures == toset(["arm64"])
    error_message = "L1: python3.14 on arm64"
  }
  assert {
    condition     = aws_lambda_layer_version.this.s3_bucket == "example-artifacts" && aws_lambda_layer_version.this.s3_key == "example/dev/terraform/layer-base-0123456789abcdef.zip" && aws_lambda_layer_version.this.source_code_hash == "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
    error_message = "L1: the code is the stored object and its SHA-256, no local file"
  }
  assert {
    condition     = aws_lambda_layer_version.this.filename == null
    error_message = "no local package"
  }
}

run "rejects_description_over_limit" {
  command = plan

  variables {
    description = join("", [for i in range(257) : "a"])
  }

  expect_failures = [var.description]
}
