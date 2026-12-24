{{ config(tags=['flights']) }}

-- First of the two scans of the flight files. Every check on the raw rows runs
-- on this one aggregate, so no test has to read the files again.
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
        flights.file_month as year_month,
        count(*) as file_rows,
        count(distinct flights.arrival_date) as distinct_days,
        min(flights.arrival_date) as first_day,
        max(flights.arrival_date) as last_day,
        count(*) filter (
            where
            flights.arrival_date is null
            or strftime(flights.arrival_date, '%Y-%m') != flights.file_month
        ) as rows_outside_month,
        count(*) filter (
            where origin_hubs.icao is not null or destination_hubs.icao is not null
        ) as rows_touching_hubs
    from flights
    left join hubs as origin_hubs on flights.origin_icao = origin_hubs.icao
    left join hubs as destination_hubs on flights.destination_icao = destination_hubs.icao
    group by flights.file_month
)

select * from final
