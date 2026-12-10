# Lambdas that access the history table (history-writer, history-reader).
# Like the calc Lambdas they run OUTSIDE any VPC: DynamoDB is reached through its
# public, IAM-authenticated endpoint, so there are no subnets, security groups, VPC
# endpoints or database credentials. Access is scoped per service by IAM (least privilege).
locals {
  env_vars = read_terragrunt_config(find_in_parent_folders("env.hcl"))

  service_name = basename(get_terragrunt_dir())

  repo_root   = get_repo_root()
  package_dir = "${local.repo_root}/aws/.build/lambdas/${local.service_name}"

  # Table actions per service. A service without an entry fails at plan time on purpose:
  # adding a consumer of the table must be an explicit decision.
  table_actions = {
    "history-writer" = ["dynamodb:PutItem"]
    "history-reader" = ["dynamodb:Query"]
  }
}

terraform {
  source = "${local.repo_root}/aws/terraform/modules/lambda-service"

  before_hook "package" {
    commands = ["plan", "apply", "destroy"]
    execute  = ["python", "${local.repo_root}/aws/scripts/package_lambda.py", local.service_name]
  }
}

dependency "security" {
  config_path = "../../platform/security"
  mock_outputs = {
    kms_key_arn = "arn:aws:kms:us-east-1:111122223333:key/mock-kms-key"
  }
}

dependency "messaging" {
  config_path = "../../platform/messaging"
  mock_outputs = {
    error_topic_arn = "arn:aws:sns:us-east-1:111122223333:mock-topic"
  }
}

dependency "data" {
  config_path                            = "../../platform/data"
  mock_outputs_merge_strategy_with_state = "shallow"
  mock_outputs = {
    table_name = "mock-history"
    table_arn  = "arn:aws:dynamodb:us-east-1:111122223333:table/mock-history"
    index_arns = {
      "by-occurred-at" = "arn:aws:dynamodb:us-east-1:111122223333:table/mock-history/index/by-occurred-at"
    }
  }
}

dependency "layers" {
  config_path = "../layers"
  mock_outputs = {
    layer_version_arns = {
      base = "arn:aws:lambda:us-east-1:111122223333:layer:mock-base:1"
    }
  }
}

inputs = {
  service_name       = local.service_name
  source_dir         = local.package_dir
  memory_size        = 256
  timeout            = 10
  log_retention_days = local.env_vars.locals.log_retention_days
  enable_xray        = local.env_vars.locals.enable_xray

  # Pinned third-party dependencies (aws/src/requirements.txt, boto3 included)
  layers = [dependency.layers.outputs.layer_version_arns["base"]]

  alarm_topic_arn = dependency.messaging.outputs.error_topic_arn
  kms_key_arn     = dependency.security.outputs.kms_key_arn

  environment_variables = {
    ENVIRONMENT             = local.env_vars.locals.env
    SERVICE_NAME            = local.service_name
    POWERTOOLS_SERVICE_NAME = local.service_name
    CORS_ALLOW_ORIGIN       = local.env_vars.locals.cors_allow_origin
    ERROR_NOTIFIER          = "sns"
    ERROR_TOPIC_ARN         = dependency.messaging.outputs.error_topic_arn
    REPOSITORY_BACKEND      = "dynamodb"
    HISTORY_TABLE_NAME      = dependency.data.outputs.table_name
  }

  iam_policy_statements = [
    {
      Effect   = "Allow"
      Action   = local.table_actions[local.service_name]
      Resource = concat([dependency.data.outputs.table_arn], values(dependency.data.outputs.index_arns))
    },
    {
      Effect   = "Allow"
      Action   = ["sns:Publish"]
      Resource = [dependency.messaging.outputs.error_topic_arn]
    },
    {
      # The table and the topic are encrypted with the project CMK.
      Effect   = "Allow"
      Action   = ["kms:Decrypt", "kms:GenerateDataKey"]
      Resource = [dependency.security.outputs.kms_key_arn]
    }
  ]
}
