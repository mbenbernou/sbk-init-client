variable "prefix" {
    description = "SBK Resource prefix"
    default = "sbk"
}

variable "suffix" {
    description = "SBK Client company short name"
}

# SBK Tenant Id
variable "tenant_id" {
    description = "SBK Tenant Id"
    default = "4ea90150-c2a1-4d1d-ba31-e3827b3b798b"
}

# subscription Id
variable "subscription_id" {
  default = "51d9598d-7822-4164-ba3a-beb067a6faeb"
}

variable "deployer_client_id" {
  description = "Terraform Deployer ARM client secret"
  default = "11eb9628-ea05-4223-9eef-63e2189158cb"
}

# ARM deployer client secret
variable "deployer_client_secret" {
  description = "Terraform Deployer ARM client secret"
  type        = string
  sensitive   = true
}

variable "location" {
  default = "francecentral"
}

variable "short_loc" {
  default = "frc"
}

variable "zones" {
  type    = list(string)
  default = ["1", "2"]
}

variable "product" {
  default = "cicd"
}

variable "iac" {
  default = "Terraform SBK IaC Infra"
}

variable "cicd_cidr" {
  default = "10.0.28.0/22"
}

variable "cicd_subnet_cidr" {
  type = map(string)
  default = {
    frontend_subnet      = "10.0.28.0/24"
    backend_subnet       = "10.0.29.0/24"
    web_delegated_subnet = "10.0.30.0/26"
    bastion_subnet       = "10.0.30.64/26"
    pls_subnet           = "10.0.30.128/25"
  }
}

variable "connectivity_firewal_private_ip" {
  default = "10.0.0.4"
}
