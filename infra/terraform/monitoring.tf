# ---------------------------------------------------------------------------
# Monitoring Azure : logs du storage, alertes, budget.
# Log Analytics : 5 Go/mois d'ingestion gratuits -> largement suffisant ici.
# ---------------------------------------------------------------------------
resource "azurerm_log_analytics_workspace" "this" {
  name                = "log-${local.name}"
  resource_group_name = azurerm_resource_group.this.name
  location            = azurerm_resource_group.this.location
  sku                 = "PerGB2018"
  retention_in_days   = 30
  daily_quota_gb      = 0.5 # garde-fou anti-surprise sur la facture
  tags                = local.tags
}

# Logs d'écriture/suppression sur le service blob (qui a écrit quoi, erreurs 4xx/5xx).
resource "azurerm_monitor_diagnostic_setting" "lake_blob" {
  name                       = "diag-blob-to-law"
  target_resource_id         = "${azurerm_storage_account.lake.id}/blobServices/default"
  log_analytics_workspace_id = azurerm_log_analytics_workspace.this.id

  enabled_log {
    category = "StorageWrite"
  }
  enabled_log {
    category = "StorageDelete"
  }
}

resource "azurerm_monitor_action_group" "email" {
  name                = "ag-${local.name}"
  resource_group_name = azurerm_resource_group.this.name
  short_name          = "ecomalert"

  email_receiver {
    name                    = "owner"
    email_address           = var.alert_email
    use_common_alert_schema = true
  }

  tags = local.tags
}

# Alerte 1 : aucune donnée écrite dans le lake depuis 24 h -> le pipeline est probablement à l'arrêt.
# Une règle de log alert coûte ~1,5 $/mois (fréquence 1 h) : désactivable via enable_ingestion_alert.
resource "azurerm_monitor_scheduled_query_rules_alert_v2" "no_ingestion" {
  count                = var.enable_ingestion_alert ? 1 : 0
  name                 = "alert-${local.name}-no-ingestion"
  resource_group_name  = azurerm_resource_group.this.name
  location             = azurerm_resource_group.this.location
  scopes               = [azurerm_log_analytics_workspace.this.id]
  description          = "Aucun fichier écrit dans bronze/ depuis 24 h"
  severity             = 2
  evaluation_frequency = "PT1H"
  window_duration      = "P1D"

  criteria {
    query                   = <<-KQL
      StorageBlobLogs
      | where OperationName in ("PutBlob", "PutBlock", "PutBlockList", "AppendFile", "FlushFile", "CreateFile")
      | where Uri contains "/bronze/"
      | summarize writes = count()
    KQL
    time_aggregation_method = "Total"
    metric_measure_column   = "writes"
    operator                = "LessThan"
    threshold               = 1
    failing_periods {
      minimum_failing_periods_to_trigger_alert = 1
      number_of_evaluation_periods             = 1
    }
  }

  action {
    action_groups = [azurerm_monitor_action_group.email.id]
  }

  auto_mitigation_enabled = true
  tags                    = local.tags

  depends_on = [azurerm_monitor_diagnostic_setting.lake_blob]
}

# Alerte 2 : erreurs côté client/serveur sur le storage (clé révoquée, droits, throttling…).
resource "azurerm_monitor_metric_alert" "storage_errors" {
  name                = "alert-${local.name}-storage-errors"
  resource_group_name = azurerm_resource_group.this.name
  scopes              = [azurerm_storage_account.lake.id]
  description         = "Plus de 10 transactions en erreur sur 1 h"
  severity            = 2
  frequency           = "PT15M"
  window_size         = "PT1H"

  criteria {
    metric_namespace = "Microsoft.Storage/storageAccounts"
    metric_name      = "Transactions"
    aggregation      = "Total"
    operator         = "GreaterThan"
    threshold        = 10

    dimension {
      name     = "ResponseType"
      operator = "Include"
      values   = ["ClientOtherError", "AuthorizationError", "ServerOtherError", "ClientThrottlingError"]
    }
  }

  action {
    action_group_id = azurerm_monitor_action_group.email.id
  }

  tags = local.tags
}

# Budget : indispensable sur un compte gratuit, on est prévenu bien avant de payer.
resource "azurerm_consumption_budget_resource_group" "this" {
  name              = "budget-${local.name}"
  resource_group_id = azurerm_resource_group.this.id
  amount            = var.monthly_budget_eur
  time_grain        = "Monthly"

  time_period {
    start_date = formatdate("YYYY-MM-01'T'00:00:00Z", timestamp())
  }

  dynamic "notification" {
    for_each = { "50" = "Actual", "80" = "Actual", "100" = "Forecasted" }
    content {
      enabled        = true
      threshold      = tonumber(notification.key)
      operator       = "GreaterThanOrEqualTo"
      threshold_type = notification.value
      contact_emails = [var.alert_email]
    }
  }

  lifecycle {
    ignore_changes = [time_period] # timestamp() changerait à chaque plan
  }
}
