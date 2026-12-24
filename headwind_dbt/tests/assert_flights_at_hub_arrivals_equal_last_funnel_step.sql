-- The arrival rows of the analysis sample are exactly the arrivals that pass the
-- last funnel step, per airport and year.
{{ config(tags=['flights']) }}

with funnel as (
    select
        icao,
        year,
        sum(n_flights) as arrivals
    from {{ ref('audit_arrival_funnel') }}
    where step = 6
    group by icao, year
),

mart as (
    select
        hub_icao as icao,
        year(event_date) as year,
        count(*) as arrivals
    from {{ ref('mart_flights_at_hub') }}
    where hub_role = 'arrival'
    group by hub_icao, year(event_date)
)

select
    funnel.icao,
    funnel.year,
    funnel.arrivals as funnel_arrivals,
    mart.arrivals as mart_arrivals
from funnel
left join mart
    on
        funnel.icao = mart.icao
        and funnel.year = mart.year
where funnel.arrivals != coalesce(mart.arrivals, 0)
