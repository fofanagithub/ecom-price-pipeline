# 🛒 E-commerce Price Pipeline

Pipeline de données de bout en bout qui **collecte les prix de sites e-commerce**, les stocke dans un **data lake Azure (ADLS Gen2)**, les **orchestre avec Airflow**, les **transforme avec dbt** et dont l'infrastructure est **déployée avec Terraform**.

```mermaid
flowchart LR
    subgraph Sources
        A[books.toscrape.com<br/>HTML statique paginé]
        B[webscraper.io<br/>JS + scroll infini]
    end
    subgraph Collecte["Scrapy + Playwright"]
        S1[Sélecteurs avec fallback<br/>selectors.yaml]
        S2[Anti-blocage<br/>UA, backoff, coupe-circuit]
        S3[Validation + dédoublonnage]
        S4[Health check<br/>+ alerte webhook]
    end
    subgraph ADLS["Azure Data Lake Gen2 (Terraform)"]
        BR[(bronze/ JSONL)]
        MO[(monitoring/ JSON)]
        GO[(gold/ Parquet)]
    end
    subgraph dbt["dbt + DuckDB"]
        SI[silver: stg_products]
        GD[gold: fct_daily_prices<br/>dim_products<br/>mart_price_changes<br/>mart_scrape_health]
    end
    A & B --> S1 --> S2 --> S3 --> BR
    S4 --> MO
    BR & MO --> SI --> GD --> GO
    AF{{Airflow DAG quotidien}} -.orchestre.-> Collecte & dbt
    AM[[Azure Monitor<br/>alertes + budget]] -.surveille.-> ADLS
```

## Ce que le projet démontre

| Mission type d'une offre Data Engineer / Scraping | Où c'est dans le code |
|---|---|
| **1. Développer des scrapers** (statique + JavaScript) | `scraper/ecom_scraper/spiders/` — Scrapy pur pour le HTML, `scrapy-playwright` pour le site JS à scroll infini |
| **2. Gérer erreurs, blocages, changements de HTML** | `middlewares.py` (détection 403/429/captcha, backoff, Retry-After, coupe-circuit), `selectors.yaml` + `extractors.py` (sélecteurs de secours, comptage des fallbacks) |
| **3. Alertes & monitoring** | `monitoring.py` (rapport de santé par run, seuils, webhook Slack/Teams/Discord, code de sortie ≠ 0), callbacks Airflow, tests de fraîcheur dbt, Azure Monitor + budget (`monitoring.tf`) |
| **4. Ingestion dans un data lake** | `storage.py` + `pipelines.py` → ADLS Gen2, partitionnement Hive `source=/ingestion_date=`, architecture médaillon bronze/silver/gold |
| **5. Orchestration** | `airflow/dags/ecom_prices_pipeline.py` — tâches parallèles par site, retries exponentiels, pool de concurrence, `trigger_rule` |
| **6. Transformation & qualité** | `dbt/` — modèles staging/marts, incrémental, 15+ tests (unicité, relations, valeurs acceptées, fraîcheur, test « warn » de sauts de prix suspects) |
| **Bonus : IaC & CI** | `infra/terraform/` (ADLS, lifecycle, Log Analytics, alertes, budget) + `.github/workflows/ci.yml` |

## Démarrage rapide (100 % local, sans Azure)

```bash
make install                 # venv + dépendances + Chromium
make test                    # 14 tests dont un crawl bout-en-bout sur des fixtures HTML
make seed                    # 14 jours de faux historique (pour avoir des variations de prix)
make scrape-books            # vrai scraping (3 pages)
make scrape-laptops          # vrai scraping avec Playwright
make dbt                     # silver + gold + tests de qualité
make export                  # gold -> Parquet (local, ou ADLS si configuré)
```

**Sous Windows** (pas de `make`) : mêmes cibles avec le script PowerShell `make.ps1`, plusieurs à la suite si besoin :
```powershell
.\make.ps1 install
.\make.ps1 test seed scrape-books scrape-laptops dbt export
.\make.ps1 help              # liste des cibles
```

Explorer le résultat :
```bash
duckdb data/warehouse.duckdb "select * from main_gold.mart_price_changes order by abs(price_delta_pct) desc limit 10"
```

## Déployer sur Azure avec Terraform

> **Compte gratuit Azure** : 200 $ de crédit utilisables pendant 30 jours, puis il faut passer en paiement à l'usage pour garder les services gratuits 12 mois. Ce projet coûte **quelques centimes à ~2 $/mois** (la règle d'alerte de logs est la ressource la plus chère : `enable_ingestion_alert = false` pour la couper). Le budget Terraform t'envoie un email à 50/80/100 % de 5 €.

```bash
# 1. Prérequis : Azure CLI + Terraform >= 1.6
az login
export ARM_SUBSCRIPTION_ID=$(az account show --query id -o tsv)

# 2. Variables
cp infra/terraform/terraform.tfvars.example infra/terraform/terraform.tfvars   # mets ton email

# 3. Déploiement
make tf-init tf-plan tf-apply

# 4. Brancher le pipeline sur le lake
make env-from-tf             # écrit AZURE_STORAGE_CONNECTION_STRING dans .env
set -a; . ./.env; set +a
make scrape-books            # les fichiers arrivent dans bronze/ sur ADLS

# 5. dbt qui lit directement ADLS
DBT_TARGET=azure BRONZE_GLOB='abfss://bronze/products/*/*/*.jsonl' \
MONITORING_GLOB='abfss://monitoring/runs/*/*/*.json' make dbt

# 6. À la fin : tout supprimer
make tf-destroy
```

Ressources créées : resource group, Storage Account ADLS Gen2 (LRS, TLS 1.2, pas d'accès public anonyme), 4 containers `bronze/silver/gold/monitoring`, politique de cycle de vie (bronze → Cool à 30 j, suppression à 365 j), Log Analytics (quota 0,5 Go/jour), diagnostic des écritures blob, groupe d'actions email, alerte « pas d'ingestion depuis 24 h », alerte « erreurs storage », budget mensuel.

## Lancer Airflow

```bash
cp .env.example .env          # (ou make env-from-tf)
make airflow-up               # http://localhost:8080
docker compose logs airflow | grep -i password    # identifiants admin du mode standalone
```

Le DAG `ecom_prices_pipeline` tourne à 05:00 UTC : `scrape.*` (en parallèle) → `dbt_source_freshness` → `dbt_build` → `export_gold_to_adls`.

## Choix techniques (à savoir défendre en entretien)

- **Sélecteurs déclaratifs avec fallbacks** : ajouter un site = un bloc YAML. Quand un fallback est utilisé, le scraper continue de collecter **et** alerte : on corrige avant la panne totale. La fixture `page-2.html` simule un redesign et le test e2e vérifie ce comportement.
- **Distinguer « blocage » et « erreur »** : 403/429/captcha → backoff + ralentissement du domaine + coupe-circuit après N blocages (on préfère s'arrêter que se faire bannir). Les 5xx/timeouts passent par le retry natif de Scrapy.
- **Code de sortie = santé du run** : un crawl qui « réussit » avec 3 produits au lieu de 1000 est un échec. `run.py` sort en 1 → Airflow retente puis alerte.
- **Bronze immuable en JSONL, gold en Parquet** : on peut tout rejouer depuis le brut si une règle de transformation change.
- **DuckDB plutôt que Synapse/Databricks** : gratuit, lit directement `abfss://`, et le SQL dbt resterait quasi identique sur Databricks ou Snowflake.
- **Deux virtualenvs dans l'image Airflow** : évite les conflits de dépendances Airflow ↔ Twisted ↔ dbt.
- **Éthique** : `ROBOTSTXT_OBEY`, AutoThrottle, concurrence limitée par un pool Airflow ; les cibles sont des sites **conçus pour s'entraîner au scraping**.

## Pistes d'amélioration (bonnes questions d'entretien)

- Remplacer la clé de compte par une **Managed Identity / Service Principal + RBAC** (`Storage Blob Data Contributor`) et stocker les secrets dans **Key Vault**.
- State Terraform distant (`backend "azurerm"`) + `terraform plan` en CI sur chaque PR.
- Faire tourner le scraper dans **Azure Container Apps Jobs** (offre gratuite mensuelle) au lieu de la machine locale.
- Proxies résidentiels / rotation d'IP pour des sites réellement protégés.
- Dashboard Power BI ou Grafana branché sur `gold/`.

## Planning sur 2 semaines (~2-3 h/jour)

| Jour | Objectif | Livrable vérifiable |
|---|---|---|
| J1 | Lire tout le code, faire tourner `make test` et `make scrape-books` | Tu sais expliquer chaque fichier du scraper |
| J2 | Ajouter un 3ᵉ site d'entraînement (ex. `quotes.toscrape.com/js` ou `scrapethissite.com`) via `selectors.yaml` | Nouveau spider + test |
| J3 | Casser volontairement un sélecteur, observer l'alerte ; brancher un webhook Discord/Slack | Capture d'écran de l'alerte |
| J4 | Créer le compte Azure, `terraform apply`, envoyer le bronze dans ADLS | Fichiers visibles dans le portail Azure |
| J5 | `dbt build` en target `azure`, lire le code SQL des marts | `dbt docs generate && dbt docs serve` |
| J6-7 | Airflow en Docker, faire tourner le DAG 2-3 jours de suite | Historique de runs dans l'UI |
| J8 | Ajouter une Managed Identity / Key Vault (piste d'amélioration n°1) | PR Terraform |
| J9 | CI GitHub Actions au vert ; ajouter `terraform plan` en CI | Badge CI dans le README |
| J10 | Dashboard (Power BI Desktop gratuit sur le Parquet gold) | Capture dans le README |
| J11-12 | Rédiger un post LinkedIn / un README final avec schéma, chiffres (nb de produits, variations de prix détectées) | Repo public propre |
| J13-14 | Préparer l'entretien : savoir défendre chaque choix technique ci-dessus, `terraform destroy` | — |

## Structure

```
scraper/ecom_scraper/   spiders, sélecteurs, middlewares anti-blocage, pipelines, monitoring
scraper/tests/          tests unitaires + e2e sur fixtures HTML (dont un "redesign")
airflow/dags/           DAG quotidien
dbt/                    modèles silver/gold + tests
infra/terraform/        infrastructure Azure
scripts/                données de démo, export gold
```
