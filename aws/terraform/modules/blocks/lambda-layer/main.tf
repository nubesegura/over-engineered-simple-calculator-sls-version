locals {
  layer_name = "lyr-${var.region_code}-${var.context}-${var.descriptor}-${var.env_type}"
}

# The package is built and stored outside Terraform; this resource only references the stored object and its
# SHA-256, so the layer changes only when the object changes. skip_destroy keeps old versions on change and on
# destroy, as the RetentionPolicy of the CloudFormation layer does (the post-destroy check lists them).
resource "aws_lambda_layer_version" "this" {
  layer_name               = local.layer_name
  description              = var.description
  s3_bucket                = var.artifact.bucket
  s3_key                   = var.artifact.key
  source_code_hash         = var.artifact.sha256_b64
  compatible_runtimes      = var.runtimes
  compatible_architectures = var.architectures
  skip_destroy             = true
}
