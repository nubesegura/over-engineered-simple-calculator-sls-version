# ---------------------------------------------------------
# Custom domain (optional): regional domain name with TLS 1.2, base path mapping to the
# stage. The certificate is shared and owned by the shared-resources repository: its ARN is read
# from SSM. The hostname records (simple alias, validation CNAMEs) are not managed here.
# ---------------------------------------------------------
locals {
  custom_domain_enabled = var.custom_domain != null
}

# Certificate ARN published by the shared-resources repository.
data "aws_ssm_parameter" "api_certificate_arn" {
  count = local.custom_domain_enabled ? 1 : 0

  name = "/${var.context}/${var.env_type}/api-certificate-arn"

  lifecycle {
    postcondition {
      condition     = startswith(self.insecure_value, "arn:aws:acm:${data.aws_region.current.region}:")
      error_message = "The SSM parameter /${var.context}/${var.env_type}/api-certificate-arn must hold a regional ACM certificate ARN. It is created by the shared-resources repository: apply it first."
    }
  }
}

# The validation records and the certificate belong to the shared-resources repository (shared certificate).
# The validation CNAME is shared by every certificate of the same name: it is forgotten from
# state, never deleted.
removed {
  from = aws_route53_record.api_validation

  lifecycle {
    destroy = false
  }
}

removed {
  from = aws_acm_certificate_validation.api

  lifecycle {
    destroy = false
  }
}

# A certificate held in this module's state is destroyed only after the custom
# domain stopped using it: the state dependencies (domain -> validation -> certificate) make
# Terraform update the domain first. The shared-resources repository monitors the shared certificate.
removed {
  from = aws_acm_certificate.api

  lifecycle {
    destroy = true
  }
}

resource "aws_api_gateway_domain_name" "api" {
  count = local.custom_domain_enabled ? 1 : 0

  domain_name              = var.custom_domain.domain_name
  regional_certificate_arn = data.aws_ssm_parameter.api_certificate_arn[0].insecure_value
  security_policy          = "TLS_1_2"

  endpoint_configuration {
    types = ["REGIONAL"]
  }
}

# The domain root maps to the stage: https://<domain>/<prefix>/<route> for every prefix in base_paths.
resource "aws_api_gateway_base_path_mapping" "api" {
  count = local.custom_domain_enabled ? 1 : 0

  api_id      = aws_api_gateway_rest_api.this.id
  stage_name  = aws_api_gateway_stage.this.stage_name
  domain_name = aws_api_gateway_domain_name.api[0].domain_name
}

# The alias record of the host name belongs to the shared-resources repository (weighted records). It is
# forgotten from state, never deleted by Terraform.
removed {
  from = aws_route53_record.api

  lifecycle {
    destroy = false
  }
}

# Published target of this backend (contract with the shared-resources repository): regional domain
# name and regional hosted zone ID of the custom domain, for its weighted records.
resource "aws_ssm_parameter" "target_dns_name" {
  count = local.custom_domain_enabled ? 1 : 0

  name        = "/${var.context}/${var.env_type}/api-backends/sls/dns-name"
  description = "Regional domain name of the sls API custom domain"
  type        = "String"
  tier        = "Standard"
  value       = aws_api_gateway_domain_name.api[0].regional_domain_name
}

resource "aws_ssm_parameter" "target_hosted_zone_id" {
  count = local.custom_domain_enabled ? 1 : 0

  name        = "/${var.context}/${var.env_type}/api-backends/sls/hosted-zone-id"
  description = "Regional hosted zone ID of the sls API custom domain"
  type        = "String"
  tier        = "Standard"
  value       = aws_api_gateway_domain_name.api[0].regional_zone_id
}
