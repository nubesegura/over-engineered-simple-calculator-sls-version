output "layer_version_arns" {
  value       = { for key, layer in aws_lambda_layer_version.this : key => layer.arn }
  description = "Map of layer key => layer version ARN (includes the version number)"
}
