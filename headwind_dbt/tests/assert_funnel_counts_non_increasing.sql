-- A funnel step never holds more arrivals than the step before it.
{{ config(tags=['flights']) }}

with funnel as (
    select
        *,
        lag(n_flights) over (
            partition by icao, year, exposure_group
            order by step
        ) as n_previous_step
    from {{ ref('audit_arrival_funnel') }}
)

select
    icao,
    year,
    exposure_group,
    step,
    n_previous_step,
    n_flights
from funnel
where n_flights > n_previous_step
