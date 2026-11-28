resource "random_string" "suffix" {
  length  = 5
  upper   = false
  special = false
}

locals {
  name = "${var.project}-${var.environment}"
  tags = merge({
    project     = var.project
    environment = var.environment
    managed_by  = "terraform"
  }, var.tags)
  lake_containers = ["bronze", "silver", "gold", "monitoring"]
}

resource "azurerm_resource_group" "this" {
  name     = "rg-${local.name}"
  location = var.location
  tags     = local.tags
}

# ---------------------------------------------------------------------------
# Data lake : Storage Account ADLS Gen2 (hierarchical namespace)
# Coût : quelques centimes/mois pour quelques Go en LRS/Hot.
# ---------------------------------------------------------------------------
resource "azurerm_storage_account" "lake" {
  name                     = "st${var.project}${random_string.suffix.result}"
  resource_group_name      = azurerm_resource_group.this.name
  location                 = azurerm_resource_group.this.location
  account_kind             = "StorageV2"
  account_tier             = "Standard"
  account_replication_type = "LRS" # le moins cher ; GRS en prod
  access_tier              = "Hot"
  is_hns_enabled           = true # = ADLS Gen2

  min_tls_version                 = "TLS1_2"
  https_traffic_only_enabled      = true
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = true # simple pour démarrer ; voir README pour passer en RBAC/Managed Identity

  dynamic "network_rules" {
    for_each = length(var.allowed_ip_ranges) > 0 ? [1] : []
    content {
      default_action = "Deny"
      ip_rules       = var.allowed_ip_ranges
      bypass         = ["AzureServices", "Logging", "Metrics"]
    }
  }

  tags = local.tags
}

resource "azurerm_storage_container" "lake" {
  for_each              = toset(local.lake_containers)
  name                  = each.key
  storage_account_id    = azurerm_storage_account.lake.id
  container_access_type = "private"
}

# Cycle de vie : le bronze vieillissant passe en Cool puis est supprimé -> maîtrise des coûts.
resource "azurerm_storage_management_policy" "lake" {
  storage_account_id = azurerm_storage_account.lake.id

  rule {
    name    = "bronze-tiering"
    enabled = true
    filters {
      prefix_match = ["bronze/"]
      blob_types   = ["blockBlob"]
    }
    actions {
      base_blob {
        tier_to_cool_after_days_since_modification_greater_than = var.bronze_cool_after_days
        delete_after_days_since_modification_greater_than       = var.bronze_delete_after_days
      }
    }
  }

  rule {
    name    = "monitoring-retention"
    enabled = true
    filters {
      prefix_match = ["monitoring/"]
      blob_types   = ["blockBlob"]
    }
    actions {
      base_blob {
        delete_after_days_since_modification_greater_than = 180
      }
    }
  }
}
