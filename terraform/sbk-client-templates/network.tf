# ########################################
# ## Create cicd VNET
# ########################################
# H
resource "azurerm_virtual_network" "cicd-vnet" {
    name = "${var.prefix}-${var.short_loc}-cicd-vnet"
    location = var.location
    resource_group_name = azurerm_resource_group.cicd-rg.name
    address_space = [var.cicd_cidr]

    tags = {
      Name = "${var.prefix}-${var.short_loc}-cicd-vnet"
      Source = var.iac
      Product = upper(var.product)
    }
}

# ########################################
# ## Create cicd Subnets: Frontend, Backend, Web Delegated, Bastion (developer)
# ########################################
# 
resource "azurerm_subnet" "cicd_fe_subnet" {
  name                 = "${var.prefix}-${var.short_loc}-cicd-frontend-subnet"
  resource_group_name  = azurerm_resource_group.cicd-rg.name
  virtual_network_name = azurerm_virtual_network.cicd-vnet.name
  address_prefixes     = [var.cicd_subnet_cidr["frontend_subnet"]]
}

resource "azurerm_subnet" "cicd_be_subnet" {
  name                 = "${var.prefix}-${var.short_loc}-cicd-backend-subnet"
  resource_group_name  = azurerm_resource_group.cicd-rg.name
  virtual_network_name = azurerm_virtual_network.cicd-vnet.name
  address_prefixes     = [var.cicd_subnet_cidr["backend_subnet"]]
}

resource "azurerm_subnet" "bastion_subnet" {
  name                 = "AzureBastionSubnet"
  resource_group_name  = azurerm_resource_group.cicd-rg.name
  virtual_network_name = azurerm_virtual_network.cicd-vnet.name
  address_prefixes     = [var.cicd_subnet_cidr["bastion_subnet"]]
}

resource "azurerm_subnet" "pls_subnet" {
  name                 = "${var.prefix}-${var.short_loc}-cicd-pls-subnet"
  resource_group_name  = azurerm_resource_group.cicd-rg.name
  virtual_network_name = azurerm_virtual_network.cicd-vnet.name
  address_prefixes     = [var.cicd_subnet_cidr["pls_subnet"]]
  # Required for PLS 
  private_link_service_network_policies_enabled = false
}

# Exemple de création d’un subnet « outbound » délégué pour la Function App
resource "azurerm_subnet" "cicd_outbound_integration" {
  name                 = "${var.prefix}-${var.short_loc}-cicd-fn-outbound-subnet"
  resource_group_name  = azurerm_resource_group.cicd-rg.name
  virtual_network_name = azurerm_virtual_network.cicd-vnet.name
  address_prefixes     = [var.cicd_subnet_cidr["web_delegated_subnet"]]

  delegation {
    name = "webfarm-delegation"

    service_delegation {
      name    = "Microsoft.Web/serverFarms"
      actions = ["Microsoft.Network/virtualNetworks/subnets/action"]
    }
  }
}

# Spoke to Hub UDR
resource "azurerm_route_table" "cicd_to_hub_rt" {
  name                = "${var.prefix}-${terraform.workspace}-${var.short_loc}-cicd-to-hub-rt"
  location            = var.location
  resource_group_name = azurerm_resource_group.cicd-rg.name

  route {
    name                   = "cicd_to_connectivity_fw"
    address_prefix         = "0.0.0.0/0"
    next_hop_type          = "VirtualAppliance"
    next_hop_in_ip_address = var.connectivity_firewal_private_ip
  }
}

/*
resource "azurerm_subnet_route_table_association" "cicd_to_hub_subnet_association" {
  subnet_id      = azurerm_subnet.cicd_fe_subnet.id
  route_table_id = azurerm_route_table.cicd_to_hub_rt.id
}
*/

# Temporary Spoke to Internet UDR
/*
resource "azurerm_route_table" "cicd_to_internet_rt" {
  name                = "${var.prefix}-${terraform.workspace}-${var.short_loc}-cicd-to-internet-rt"
  location            = var.location
  resource_group_name = azurerm_resource_group.cicd-rg.name

  route {
    name                   = "cicd_to_internet"
    address_prefix         = "0.0.0.0/0"
    next_hop_type          = "Internet"
  }
}



resource "azurerm_subnet_route_table_association" "cicd_to_internet_subnet_association" {
  subnet_id      = azurerm_subnet.cicd_fe_subnet.id
  route_table_id = azurerm_route_table.cicd_to_internet_rt.id
}

resource "azurerm_subnet_route_table_association" "cicd_web_delegated_to_internet_subnet_association" {
  subnet_id      = azurerm_subnet.cicd_outbound_integration.id
  route_table_id = azurerm_route_table.cicd_to_internet_rt.id
}
*/
