-- The arrival rows of the analysis sample are exactly the arrivals that pass the
-- last funnel step, per airport, year and exposure group. The funnel and the mart
-- each read the weather of an arrival: a rule changed in one of them moves
-- arrivals between the groups and shows here.
{{ config(tags=['flights']) }}

with funnel as (
    select
        icao,
        year,
        exposure_group,
        sum(n_flights) as arrivals
    from {{ ref('audit_arrival_funnel') }}
    where step = 6
    group by icao, year, exposure_group
),

mart as (
    select
        hub_icao as icao,
        year(event_date) as year,
        case
            when exposure_primary in ({{ quoted_list(var('adverse_classes')) }}) then 'adverse'
            when exposure_primary = 'benign' then 'benign'
            else 'other'
        end as exposure_group,
        count(*) as arrivals
    from {{ ref('mart_flights_at_hub') }}
    where hub_role = 'arrival'
    group by all
)

select
    funnel.icao,
    funnel.year,
    funnel.exposure_group,
    funnel.arrivals as funnel_arrivals,
    mart.arrivals as mart_arrivals
from funnel
left join mart
    on
        funnel.icao = mart.icao
        and funnel.year = mart.year
        and funnel.exposure_group = mart.exposure_group
where funnel.arrivals != coalesce(mart.arrivals, 0)
