resource "azurerm_bastion_host" "bastion" {
  name                = "${var.prefix}-${terraform.workspace}-${var.short_loc}-cicd-bastion"
  resource_group_name = azurerm_resource_group.cicd-rg.name
  location            = var.location
  virtual_network_id = azurerm_virtual_network.cicd-vnet.id

  sku = "Developer"  # Utilisation du SKU Developer
}