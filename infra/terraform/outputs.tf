output "resource_group" {
  value = azurerm_resource_group.this.name
}

output "storage_account_name" {
  value = azurerm_storage_account.lake.name
}

output "adls_dfs_endpoint" {
  value = azurerm_storage_account.lake.primary_dfs_endpoint
}

output "lake_containers" {
  value = [for c in azurerm_storage_container.lake : c.name]
}

output "storage_connection_string" {
  description = "À mettre dans .env : terraform output -raw storage_connection_string"
  value       = azurerm_storage_account.lake.primary_connection_string
  sensitive   = true
}

output "log_analytics_workspace_id" {
  value = azurerm_log_analytics_workspace.this.workspace_id
}
