terraform {
  backend "s3" {
    bucket         = "lassare-tf-state-123456789012"
    key            = "dev/terraform.tfstate"
    region         = "us-east-1"
    encrypt        = true
    dynamodb_table = "lassare-terraform-locks"
  }
}
