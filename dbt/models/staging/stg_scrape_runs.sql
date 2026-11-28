select
    spider                                   as source,
    run_id,
    cast(finished_at as timestamp)           as finished_at,
    finish_reason,
    healthy,
    len(problems)                            as problems_count,
    array_to_string(problems, ' | ')         as problems,
    metrics.items_scraped                    as items_scraped,
    metrics.items_dropped                    as items_dropped,
    metrics.error_rate                       as error_rate,
    metrics.drop_rate                        as drop_rate,
    metrics.fallback_rate                    as fallback_rate,
    metrics.blocks                           as blocks
from {{ source('monitoring', 'scrape_runs') }}
