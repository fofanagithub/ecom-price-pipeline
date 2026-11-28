-- Gold : santé du scraping par source et par jour (alimente un dashboard Power BI / Grafana).
select
    source,
    cast(finished_at as date)                  as run_date,
    count(*)                                   as runs,
    sum(case when healthy then 1 else 0 end)   as healthy_runs,
    sum(items_scraped)                         as items_scraped,
    sum(items_dropped)                         as items_dropped,
    round(avg(error_rate), 4)                  as avg_error_rate,
    round(max(fallback_rate), 4)               as max_fallback_rate,
    sum(blocks)                                as blocks
from {{ ref('stg_scrape_runs') }}
group by 1, 2
