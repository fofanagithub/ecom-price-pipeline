-- Silver : typage, nettoyage, clé produit stable, 1 observation par produit et par jour.
with src as (
    select * from {{ source('bronze', 'products') }}
),

cleaned as (
    select
        md5(source || '|' || url)                          as product_id,
        source,
        trim(title)                                        as title,
        cast(price as decimal(12, 2))                      as price,
        upper(coalesce(currency, 'UNK'))                   as currency,
        case
            when availability is null then null
            when lower(availability) like '%in stock%' then true
            else false
        end                                                as in_stock,
        try_cast(rating as integer)                        as rating,
        url,
        image_url,
        run_id,
        cast(scraped_at as timestamp)                      as scraped_at,
        cast(ingested_at as timestamp)                     as ingested_at,
        cast(cast(scraped_at as timestamp) as date)        as price_date,
        coalesce(json_array_length(to_json(_selector_fallbacks)), 0) > 0 as extracted_with_fallback,
        filename                                           as bronze_file
    from src
    where price is not null
      and price > 0
      and url is not null
)

select *
from cleaned
qualify row_number() over (partition by product_id, price_date order by scraped_at desc) = 1
