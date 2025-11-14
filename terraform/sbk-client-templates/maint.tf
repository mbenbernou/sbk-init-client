terraform {
    required_providers {
        azurerm = {
            source  = "hashicorp/azurerm"
        }
    }
}

provider "azurerm" {
  client_id       = var.deployer_client_id
  subscription_id = var.subscription_id
  tenant_id       = var.tenant_id
  client_secret   = var.deployer_client_secret
  features {
    resource_group {
      prevent_deletion_if_contains_resources = true
    }
  }
}

terraform {
  backend "azurerm" {
    use_azuread_auth     = true
    tenant_id            = "4ea90150-c2a1-4d1d-ba31-e3827b3b798b"
    client_id            = "668f4b08-fcfc-46cc-a5eb-08fe80b9d585"
    subscription_id      = "51d9598d-7822-4164-ba3a-beb067a6faeb"
    resource_group_name  = "sbk-frc-tfstate-rg"
    storage_account_name = "sbkcicdtfstate"
    container_name       = "tfstate"
    key                  = "sbk-cicd/cicd-core.tfstate"
  }
}

#Create azure resource group
resource "azurerm_resource_group" "cicd-rg" {
    name = "${var.prefix}-${var.short_loc}-core-rg"
    location = var.location
}
