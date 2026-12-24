-- Every deduplicated flight has a study or reserve airport at one end at least.
{{ config(tags=['flights']) }}

with hubs as (
    select icao
    from {{ ref('int_airports_ranked') }}
    where role in ('study', 'reserve')
)

select
    flights.flight_id,
    flights.origin_icao,
    flights.destination_icao
from {{ ref('int_flights_scoped') }} as flights
left join hubs as origin_hubs on flights.origin_icao = origin_hubs.icao
left join hubs as destination_hubs on flights.destination_icao = destination_hubs.icao
where origin_hubs.icao is null and destination_hubs.icao is null
