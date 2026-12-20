resource "aws_wafv2_web_acl" "acl" {}
resource "aws_wafv2_web_acl_logging_configuration" "log" {}
resource "aws_backup_vault" "vault" {}
resource "aws_backup_plan" "plan" {}
resource "aws_api_gateway_account" "account" {}
resource "aws_acm_certificate" "cert" {}
resource "aws_acm_certificate_validation" "validation" {}
resource "aws_route53_record" "record" {}
resource "aws_route53_zone" "zone" {}
resource "aws_s3_bucket" "bucket" {}
resource "aws_s3_bucket_public_access_block" "bucket" {
  bucket                  = aws_s3_bucket.bucket.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}
resource "aws_s3_bucket_versioning" "bucket" {
  bucket = aws_s3_bucket.bucket.id
  versioning_configuration {
    status = "Enabled"
  }
}
resource "aws_cloudtrail" "trail" {}
resource "aws_config_config_rule" "rule" {}
resource "aws_guardduty_detector" "detector" {}
resource "aws_securityhub_account" "hub" {}
resource "aws_iam_openid_connect_provider" "oidc" {}
