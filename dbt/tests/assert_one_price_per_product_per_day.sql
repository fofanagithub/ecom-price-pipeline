-- Unicité du grain de la table de faits.
select product_id, price_date, count(*) as n
from {{ ref('fct_daily_prices') }}
group by 1, 2
having count(*) > 1
