-- Gold : historique des prix (1 ligne = 1 produit x 1 jour). Incrémental : on ne retraite
-- que les jours récents, ce qui reste rapide même avec des mois d'historique.
{{ config(
    materialized='incremental',
    unique_key=['product_id', 'price_date'],
    incremental_strategy='delete+insert'
) }}

select
    product_id,
    price_date,
    source,
    price,
    currency,
    in_stock,
    extracted_with_fallback,
    run_id,
    scraped_at
from {{ ref('stg_products') }}
{% if is_incremental() %}
where price_date >= (select max(price_date) - interval 3 day from {{ this }})
{% endif %}
