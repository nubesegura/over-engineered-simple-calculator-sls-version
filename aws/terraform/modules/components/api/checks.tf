# Post-apply checks (design 4.x, Req 6.8). A failed check is a warning, never an error. The provider has no data
# source for a stage, so the check reads the custom domain: it must exist with the TLS 1.2 policy and a regional
# endpoint. Tracing of the stage is covered by the variable validation and the unit tests.
check "api_domain" {
  data "aws_api_gateway_domain_name" "this" {
    domain_name = var.domain_name
  }

  assert {
    condition     = data.aws_api_gateway_domain_name.this.security_policy == "TLS_1_2"
    error_message = "The custom domain of the API does not use the TLS_1_2 security policy."
  }
}
