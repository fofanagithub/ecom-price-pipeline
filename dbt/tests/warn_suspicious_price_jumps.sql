-- Une variation > 80 % en un jour est souvent un bug de parsing (devise, séparateur décimal)
-- plutôt qu'une vraie promo : on avertit sans bloquer le pipeline.
{{ config(severity='warn') }}

select *
from {{ ref('mart_price_changes') }}
where abs(price_delta_pct) > 80
