.PHONY: install test seed dbt scrape-books scrape-laptops export airflow-up airflow-down tf-init tf-plan tf-apply tf-destroy env-from-tf

install:            ## venv local pour développer sans Docker
	python -m venv .venv && . .venv/bin/activate && pip install -r requirements-scraper.txt -r requirements-dbt.txt && playwright install chromium

test:
	cd scraper && pytest -q

seed:               ## 14 jours de fausses données pour développer dbt
	python scripts/seed_demo_data.py --days 14

scrape-books:
	cd scraper && python -m ecom_scraper.run --spider books_toscrape --max-pages 3 --min-items 50

scrape-laptops:
	cd scraper && python -m ecom_scraper.run --spider webscraper_laptops

dbt:
	cd dbt && dbt build --profiles-dir .

export:
	python scripts/export_gold.py

airflow-up:
	docker compose up -d --build && echo "UI : http://localhost:8080"

airflow-down:
	docker compose down

tf-init:
	cd infra/terraform && terraform init

tf-plan:
	cd infra/terraform && terraform plan -out tfplan

tf-apply:
	cd infra/terraform && terraform apply tfplan

tf-destroy:         ## à lancer à la fin pour ne rien payer
	cd infra/terraform && terraform destroy

env-from-tf:        ## écrit la connection string ADLS dans .env
	@test -f .env || cp .env.example .env
	@sed -i.bak "s|^AZURE_STORAGE_CONNECTION_STRING=.*|AZURE_STORAGE_CONNECTION_STRING=$$(cd infra/terraform && terraform output -raw storage_connection_string)|" .env && rm -f .env.bak
	@echo ".env mis à jour"
