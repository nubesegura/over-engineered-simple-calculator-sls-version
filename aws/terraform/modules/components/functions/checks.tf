# Post-apply checks (design 4.x, Req 6.8). A failed check is a warning, never an error. Nested data blocks accept no
# for_each, so the first function (in key order) stands for all: tracing is one setting shared by every function.
check "function_tracing" {
  data "aws_lambda_function" "sample" {
    function_name = module.function[sort(keys(var.functions))[0]].function_name
  }

  assert {
    condition     = data.aws_lambda_function.sample.tracing_config[0].mode == (var.enable_xray ? "Active" : "PassThrough")
    error_message = "Tracing of the functions differs from the protection profile (expected ${var.enable_xray ? "Active" : "PassThrough"})."
  }
}
