data "aws_region" "current" {}

locals {
  # Team naming convention: <acronym>-<region>-<context>[-<descriptor>]-<env-type>
  name_mid = "${replace(data.aws_region.current.region, "-", "")}-${var.context}"
}

# ---------------------------------------------------------
# Packaging (the content is built by scripts/build_layer.py
# from the requirements with pinned versions)
# ---------------------------------------------------------
data "archive_file" "layer_zip" {
  for_each = var.layers

  type        = "zip"
  source_dir  = each.value.source_dir
  output_path = "${path.module}/.terraform/archives/lyr-${local.name_mid}-${each.key}-${var.env_type}.zip"
  excludes    = [".requirements.sha256"]
}

# ---------------------------------------------------------
# Layers
# ---------------------------------------------------------
resource "aws_lambda_layer_version" "this" {
  for_each = var.layers

  layer_name               = "lyr-${local.name_mid}-${each.key}-${var.env_type}"
  description              = each.value.description
  filename                 = data.archive_file.layer_zip[each.key].output_path
  source_code_hash         = data.archive_file.layer_zip[each.key].output_base64sha256
  compatible_runtimes      = var.compatible_runtimes
  compatible_architectures = var.compatible_architectures
}
