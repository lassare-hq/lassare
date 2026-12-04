terraform {
  backend "s3" {
    bucket         = "lassare-terraform-state"
    key            = "github-oidc/terraform.tfstate"
    region         = "us-east-1"
    encrypt        = true
    dynamodb_table = "lassare-terraform-locks"
  }
}
