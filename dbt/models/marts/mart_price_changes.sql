-- Gold : variations de prix d'un jour d'observation au suivant (promos, hausses).
with priced as (
    select
        product_id,
        source,
        price_date,
        price,
        lag(price)      over w as previous_price,
        lag(price_date) over w as previous_price_date
    from {{ ref('fct_daily_prices') }}
    window w as (partition by product_id order by price_date)
)

select
    p.product_id,
    d.title,
    p.source,
    p.previous_price_date,
    p.price_date,
    p.previous_price,
    p.price,
    p.price - p.previous_price                                        as price_delta,
    round(100.0 * (p.price - p.previous_price) / p.previous_price, 2) as price_delta_pct,
    case when p.price < p.previous_price then 'drop' else 'increase' end as change_type
from priced p
join {{ ref('dim_products') }} d using (product_id)
where p.previous_price is not null
  and p.price <> p.previous_price
