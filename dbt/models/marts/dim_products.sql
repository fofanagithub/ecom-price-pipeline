-- Gold : dimension produit (dernier état connu + dates de première/dernière observation).
with ranked as (
    select
        *,
        row_number() over (partition by product_id order by scraped_at desc) as rn
    from {{ ref('stg_products') }}
),

bounds as (
    select
        product_id,
        min(price_date) as first_seen_date,
        max(price_date) as last_seen_date,
        count(*)        as days_observed,
        min(price)      as min_price,
        max(price)      as max_price
    from {{ ref('stg_products') }}
    group by 1
)

select
    r.product_id,
    r.source,
    r.title,
    r.url,
    r.image_url,
    r.rating,
    r.currency,
    r.price          as current_price,
    r.in_stock       as currently_in_stock,
    b.min_price,
    b.max_price,
    b.first_seen_date,
    b.last_seen_date,
    b.days_observed,
    b.last_seen_date < current_date - interval 3 day as is_delisted
from ranked r
join bounds b using (product_id)
where r.rn = 1
