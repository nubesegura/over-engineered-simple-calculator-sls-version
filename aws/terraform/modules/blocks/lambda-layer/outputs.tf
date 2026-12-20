output "layer_name" {
  description = "Layer name."
  value       = aws_lambda_layer_version.this.layer_name
}

output "layer_version_arn" {
  description = "ARN of the published layer version."
  value       = aws_lambda_layer_version.this.arn
}

output "effective_settings" {
  description = "Settings the layer was configured with (read by the unit tests of the components)."
  value = {
    layer_name       = aws_lambda_layer_version.this.layer_name
    description      = aws_lambda_layer_version.this.description
    runtimes         = sort(tolist(aws_lambda_layer_version.this.compatible_runtimes))
    architectures    = sort(tolist(aws_lambda_layer_version.this.compatible_architectures))
    s3_bucket        = aws_lambda_layer_version.this.s3_bucket
    s3_key           = aws_lambda_layer_version.this.s3_key
    source_code_hash = aws_lambda_layer_version.this.source_code_hash
    skip_destroy     = aws_lambda_layer_version.this.skip_destroy
  }
}
