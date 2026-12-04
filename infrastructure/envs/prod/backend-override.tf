# Backend configuration for production environment
terraform {
  backend "s3" {
    bucket         = "lassare-terraform-state"
    key            = "prod/terraform.tfstate"
    region         = "us-east-1"
    encrypt        = true
    dynamodb_table = "lassare-terraform-locks"
  }
}
