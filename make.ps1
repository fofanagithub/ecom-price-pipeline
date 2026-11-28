# Equivalent Windows (PowerShell) du Makefile.
# Usage :  .\make.ps1 <cible> [<cible> ...]      ex. .\make.ps1 seed scrape-books dbt export
#          .\make.ps1 help
[CmdletBinding()]
param([Parameter(Position = 0, ValueFromRemainingArguments = $true)][string[]]$Targets = @("help"))

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
$VenvScripts = Join-Path $Root ".venv\Scripts"
$Py = Join-Path $VenvScripts "python.exe"
$env:PYTHONIOENCODING = "utf-8"   # accents corrects dans la console

function Invoke-Step([string]$Dir, [scriptblock]$Block) {
    Push-Location (Join-Path $Root $Dir)
    # PowerShell 5.1 transforme le stderr des programmes (logs Scrapy, dbt) en erreurs bloquantes
    # quand la sortie est redirigee : on ne juge que le code de sortie.
    $ErrorActionPreference = "Continue"
    try {
        & $Block
        if ($LASTEXITCODE -ne 0) { throw "Echec (code $LASTEXITCODE)" }
    } finally { Pop-Location }
}

function Assert-Venv {
    if (-not (Test-Path $Py)) { throw "Pas de .venv : lance d'abord .\make.ps1 install" }
}

$Tasks = [ordered]@{
    "install"        = { # venv local + dependances + Chromium
        if (-not (Test-Path $Py)) { Invoke-Step "." { python -m venv .venv } }
        Invoke-Step "." { & $Py -m pip install --upgrade pip }
        Invoke-Step "." { & $Py -m pip install -r requirements-scraper.txt -r requirements-dbt.txt }
        Invoke-Step "." { & (Join-Path $VenvScripts "playwright.exe") install chromium }
    }
    "test"           = { Assert-Venv; Invoke-Step "scraper" { & $Py -m pytest -q } }
    "seed"           = { Assert-Venv; Invoke-Step "." { & $Py scripts/seed_demo_data.py --days 14 } }
    "scrape-books"   = { Assert-Venv; Invoke-Step "scraper" { & $Py -m ecom_scraper.run --spider books_toscrape --max-pages 3 --min-items 50 } }
    "scrape-laptops" = { Assert-Venv; Invoke-Step "scraper" { & $Py -m ecom_scraper.run --spider webscraper_laptops } }
    "dbt"            = { Assert-Venv; Invoke-Step "dbt" { & (Join-Path $VenvScripts "dbt.exe") build --profiles-dir . } }
    "export"         = { Assert-Venv; Invoke-Step "." { & $Py scripts/export_gold.py } }
    "airflow-up"     = { Invoke-Step "." { docker compose up -d --build }; Write-Host "UI : http://localhost:8080" }
    "airflow-down"   = { Invoke-Step "." { docker compose down } }
    "tf-init"        = { Invoke-Step "infra/terraform" { terraform init } }
    "tf-plan"        = { Invoke-Step "infra/terraform" { terraform plan -out tfplan } }
    "tf-apply"       = { Invoke-Step "infra/terraform" { terraform apply tfplan } }
    "tf-destroy"     = { Invoke-Step "infra/terraform" { terraform destroy } }  # a lancer a la fin pour ne rien payer
    "env-from-tf"    = { # ecrit la connection string ADLS dans .env
        $envFile = Join-Path $Root ".env"
        if (-not (Test-Path $envFile)) { Copy-Item (Join-Path $Root ".env.example") $envFile }
        Push-Location (Join-Path $Root "infra/terraform")
        try { $cs = terraform output -raw storage_connection_string } finally { Pop-Location }
        if ($LASTEXITCODE -ne 0) { throw "terraform output a echoue" }
        $lines = Get-Content $envFile | ForEach-Object {
            if ($_ -match '^AZURE_STORAGE_CONNECTION_STRING=') { "AZURE_STORAGE_CONNECTION_STRING=$cs" } else { $_ }
        }
        [IO.File]::WriteAllLines($envFile, [string[]]$lines)   # UTF-8 sans BOM
        Write-Host ".env mis a jour"
    }
}

if ($Targets -contains "help") {
    Write-Host "Cibles : $($Tasks.Keys -join ', ')"
    Write-Host "Exemple : .\make.ps1 install test seed scrape-books scrape-laptops dbt export"
    return
}

foreach ($t in $Targets) {
    if (-not $Tasks.Contains($t)) { throw "Cible inconnue : $t (voir .\make.ps1 help)" }
}
foreach ($t in $Targets) {
    Write-Host "==> $t" -ForegroundColor Cyan
    & $Tasks[$t]
}
