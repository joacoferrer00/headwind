-- The capture mart counts every deduplicated flight end at a study or reserve
-- airport once: per airport, its arrivals and departures equal the flights of
-- int_flights_scoped with that airport as destination and as origin.
{{ config(tags=['flights']) }}

with mart as (
    select
        icao,
        sum(opensky_arrivals) as arrivals,
        sum(opensky_departures) as departures
    from {{ ref('mart_capture_month') }}
    group by icao
),

flights as (
    select * from {{ ref('int_flights_scoped') }}
),

scoped_arrivals as (
    select
        destination_icao as icao,
        count(*) as flights
    from flights
    group by destination_icao
),

scoped_departures as (
    select
        origin_icao as icao,
        count(*) as flights
    from flights
    group by origin_icao
)

select
    mart.icao,
    mart.arrivals as mart_arrivals,
    scoped_arrivals.flights as scoped_arrivals,
    mart.departures as mart_departures,
    scoped_departures.flights as scoped_departures
from mart
left join scoped_arrivals on mart.icao = scoped_arrivals.icao
left join scoped_departures on mart.icao = scoped_departures.icao
where
    mart.arrivals != coalesce(scoped_arrivals.flights, 0)
    or mart.departures != coalesce(scoped_departures.flights, 0)
