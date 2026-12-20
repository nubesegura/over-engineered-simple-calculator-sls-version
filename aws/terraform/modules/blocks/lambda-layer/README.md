# lambda-layer

Layer version from an S3 object; old versions are kept on change and on destroy.

Status: implemented; `terraform test` covers row L1 (`tests/lambda_layer.tftest.hcl`). `effective_settings` exposes what the layer was configured with, for the component tests.

## Inputs

`context`, `region_code`, `env_type`, `descriptor`, `description`, `artifact`, `runtimes`, `architectures`.

## Outputs

`layer_name`, `layer_version_arn`, `effective_settings`.

## Example

```hcl
module "lambda_layer" {
  source = "../../blocks/lambda-layer"

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type
  # ... block inputs
}
```
