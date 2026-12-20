module "kms_key" {
  source = "../../blocks/kms-key"

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type

  deletion_window_days = var.kms_deletion_window_days
  via_services         = ["sqs", "sns", "dynamodb"]
  service_producers    = ["events.amazonaws.com", "cloudwatch.amazonaws.com"]
  description          = "Main CMK of ${var.context} (${var.env_type})"
}
