output "kms_key_arn" {
  value       = aws_kms_key.main.arn
  description = "ARN of the main KMS CMK"
}
