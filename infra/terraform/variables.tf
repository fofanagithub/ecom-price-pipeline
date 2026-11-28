variable "project" {
  description = "Préfixe des ressources (minuscules, sans tiret, ≤ 10 caractères)"
  type        = string
  default     = "ecomprice"

  validation {
    condition     = can(regex("^[a-z0-9]{3,10}$", var.project))
    error_message = "3 à 10 caractères, minuscules et chiffres uniquement (contrainte des noms de storage account)."
  }
}

variable "environment" {
  type    = string
  default = "dev"
}

variable "location" {
  description = "Région Azure. francecentral / westeurope sont proches du Maroc."
  type        = string
  default     = "francecentral"
}

variable "alert_email" {
  description = "Email qui reçoit les alertes de monitoring et de budget"
  type        = string
}

variable "monthly_budget_eur" {
  description = "Budget mensuel du resource group ; alertes à 50/80/100 %"
  type        = number
  default     = 5
}

variable "bronze_cool_after_days" {
  type    = number
  default = 30
}

variable "bronze_delete_after_days" {
  type    = number
  default = 365
}

variable "allowed_ip_ranges" {
  description = "IP publiques autorisées sur le storage (ex. [\"41.x.x.x\"]). Vide = accès public avec clé."
  type        = list(string)
  default     = []
}

variable "tags" {
  type    = map(string)
  default = {}
}

variable "enable_ingestion_alert" {
  description = "Alerte « aucune donnée depuis 24 h » (log alert, ~1,5 $/mois)"
  type        = bool
  default     = true
}
