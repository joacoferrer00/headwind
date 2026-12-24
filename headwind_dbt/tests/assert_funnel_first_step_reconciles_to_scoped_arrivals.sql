-- The first funnel step holds every deduplicated arrival at a study or reserve
-- airport: nothing is lost before the funnel starts counting.
{{ config(tags=['flights']) }}

with funnel as (
    select
        icao,
        sum(n_flights) as arrivals
    from {{ ref('audit_arrival_funnel') }}
    where step = 1
    group by icao
),

scoped as (
    select
        destination_icao as icao,
        count(*) as arrivals
    from {{ ref('int_flights_scoped') }}
    group by destination_icao
)

select
    funnel.icao,
    funnel.arrivals as funnel_arrivals,
    scoped.arrivals as scoped_arrivals
from funnel
left join scoped on funnel.icao = scoped.icao
where funnel.arrivals != coalesce(scoped.arrivals, 0)
