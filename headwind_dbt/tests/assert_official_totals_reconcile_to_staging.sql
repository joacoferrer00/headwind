-- Zero-filling must neither lose nor invent a movement: per airport and year,
-- the day mart and the official file agree on rows, departures, arrivals and
-- movements. A row here is an airport-year where they differ.
with mart as (
    select
        icao,
        year,
        count(*) filter (where official_row_present) as official_rows,
        sum(departures) as departures,
        sum(arrivals) as arrivals,
        sum(movements) as movements
    from {{ ref('mart_airport_day') }}
    group by icao, year
),

staging as (
    select
        icao,
        year(flight_date) as year,
        count(*) as official_rows,
        sum(departures) as departures,
        sum(arrivals) as arrivals,
        sum(movements) as movements
    from {{ ref('stg_eurocontrol__airport_traffic') }}
    group by icao, year(flight_date)
)

select
    mart.icao,
    mart.year,
    mart.official_rows as mart_rows,
    staging.official_rows as staging_rows,
    mart.movements as mart_movements,
    staging.movements as staging_movements
from mart
left join staging
    on
        mart.icao = staging.icao
        and mart.year = staging.year
where
    mart.official_rows != coalesce(staging.official_rows, 0)
    or mart.departures != coalesce(staging.departures, 0)
    or mart.arrivals != coalesce(staging.arrivals, 0)
    or mart.movements != coalesce(staging.movements, 0)
