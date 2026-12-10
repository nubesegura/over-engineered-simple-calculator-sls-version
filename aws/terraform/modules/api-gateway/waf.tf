# ---------------------------------------------------------
# WAF on the stage (prod: enable_waf = true in env.hcl). AWS managed rule groups plus a
# per-IP rate limit, CloudWatch metrics and logs (WAF-01..03, APIGateway.4).
# ---------------------------------------------------------
locals {
  waf_managed_rule_groups = {
    "aws-ip-reputation"   = { priority = 0, name = "AWSManagedRulesAmazonIpReputationList" }
    "aws-common"          = { priority = 1, name = "AWSManagedRulesCommonRuleSet" }
    "aws-known-bad-input" = { priority = 2, name = "AWSManagedRulesKnownBadInputsRuleSet" }
  }
  waf_name = "waf-${local.name_mid}-api-${var.env_type}"
}

resource "aws_wafv2_web_acl" "api" {
  count = var.enable_waf ? 1 : 0

  name        = local.waf_name
  description = "Protects the ${local.api_name} stage"
  scope       = "REGIONAL"

  default_action {
    allow {}
  }

  dynamic "rule" {
    for_each = local.waf_managed_rule_groups
    content {
      name     = rule.key
      priority = rule.value.priority

      override_action {
        none {}
      }

      statement {
        managed_rule_group_statement {
          vendor_name = "AWS"
          name        = rule.value.name
        }
      }

      visibility_config {
        cloudwatch_metrics_enabled = true
        sampled_requests_enabled   = true
        metric_name                = "${local.waf_name}-${rule.key}"
      }
    }
  }

  rule {
    name     = "rate-limit-per-ip"
    priority = 10

    action {
      block {}
    }

    statement {
      rate_based_statement {
        limit              = var.waf_rate_limit_per_5min
        aggregate_key_type = "IP"
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      sampled_requests_enabled   = true
      metric_name                = "${local.waf_name}-rate-limit-per-ip"
    }
  }

  visibility_config {
    cloudwatch_metrics_enabled = true
    sampled_requests_enabled   = true
    metric_name                = local.waf_name
  }
}

resource "aws_wafv2_web_acl_association" "api" {
  count = var.enable_waf ? 1 : 0

  resource_arn = aws_api_gateway_stage.this.arn
  web_acl_arn  = aws_wafv2_web_acl.api[0].arn
}

# WAF only accepts log groups whose name starts with "aws-waf-logs-" (AWS-imposed format).
resource "aws_cloudwatch_log_group" "waf" {
  count = var.enable_waf ? 1 : 0

  name              = "aws-waf-logs-${local.name_mid}-api-${var.env_type}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn
}

resource "aws_wafv2_web_acl_logging_configuration" "api" {
  count = var.enable_waf ? 1 : 0

  resource_arn            = aws_wafv2_web_acl.api[0].arn
  log_destination_configs = [aws_cloudwatch_log_group.waf[0].arn]
}
