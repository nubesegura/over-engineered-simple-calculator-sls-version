module "kms_key" {
  source = "git::https://github.com/nubesegura/nubesegura-terraform-modules.git//blocks/aws/kms-key?ref=v1.0.0"

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type

  deletion_window_days = var.kms_deletion_window_days
  via_services         = ["sqs", "sns", "dynamodb"]
  service_producers    = ["events.amazonaws.com", "cloudwatch.amazonaws.com"]
  description          = "Main CMK of ${var.context} (${var.env_type})"
}
