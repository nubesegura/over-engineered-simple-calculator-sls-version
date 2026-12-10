include "root" {
  path = find_in_parent_folders("root.hcl")
}

# Reads/writes the DynamoDB history table.
include "envcommon" {
  path = "${dirname(find_in_parent_folders("root.hcl"))}/common/lambda-service-data.hcl"
}

dependency "sqs_history" {
  config_path = "../../platform/sqs-history"
  mock_outputs = {
    queue_arn   = "arn:aws:sqs:us-east-1:111122223333:mock-queue"
    kms_key_arn = "arn:aws:kms:us-east-1:111122223333:key/mock-kms-key"
  }
}

# Keys that differ from the envcommon ones: with the default (shallow) merge they are
# added without replacing iam_policy_statements, environment_variables, etc.
inputs = {
  # The queue visibility timeout (60 s) must be >= 6 x this value.
  timeout = 10

  sqs_event_source = {
    queue_arn           = dependency.sqs_history.outputs.queue_arn
    batch_size          = 10
    maximum_concurrency = 5
  }

  extra_iam_policy_statements = [
    {
      Effect   = "Allow"
      Action   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
      Resource = [dependency.sqs_history.outputs.queue_arn]
    },
    {
      # The queue is encrypted with the CMK: reading messages requires kms:Decrypt.
      Effect   = "Allow"
      Action   = ["kms:Decrypt"]
      Resource = [dependency.sqs_history.outputs.kms_key_arn]
    }
  ]
}
