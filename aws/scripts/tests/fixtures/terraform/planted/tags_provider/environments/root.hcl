locals {
  mandatory_tags = {
    "team-owner"   = "team-a"
    "project-name" = "project-a"
    "app-name"     = "app-a"
    "repo-name"    = "demo-repository"
    "env-type"     = "dev"
  }
}

generate "provider" {
  path     = "provider.tf"
  contents = <<EOT
provider "aws" {
  region = "us-east-2"
}

provider "aws" {
  alias  = "us_east_1"
  region = "us-east-1"

  default_tags {
    tags = {
      "team-owner" = "x"
    }
  }
}
EOT
}
