-- The baseline year of an airport-month is the year named by the override seed
-- where a row exists, and 2019 everywhere else.
with months as (
    select * from {{ ref('mart_airport_month') }}
),

overrides as (
    select * from {{ ref('baseline_overrides') }}
)

select
    months.icao,
    months.year_month,
    months.baseline_year,
    overrides.baseline_year as override_year
from months
left join overrides
    on
        months.icao = overrides.icao
        and months.month_num = overrides.month_num
where months.baseline_year != coalesce(overrides.baseline_year, {{ var('baseline_year') }})
