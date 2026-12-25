{{ config(tags=['flights']) }}

-- Second and last scan of the flight files: keep the rows with a study or
-- reserve airport at either end, before anything is sorted.
with flights as (
    select * from {{ ref('stg_opensky__flights') }}
),

hubs as (
    select icao
    from {{ ref('int_airports_ranked') }}
    where role in ('study', 'reserve')
),

final as (
    select
        flights.icao24,
        flights.callsign,
        flights.origin_icao,
        flights.destination_icao,
        flights.first_seen_at,
        flights.last_seen_at,
        flights.arrival_date,
        flights.altitude_first_m,
        flights.altitude_last_m,
        flights.file_month
    from flights
    left join hubs as origin_hubs on flights.origin_icao = origin_hubs.icao
    left join hubs as destination_hubs on flights.destination_icao = destination_hubs.icao
    where origin_hubs.icao is not null or destination_hubs.icao is not null
)

select * from final
