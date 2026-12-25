-- Deduplication keeps exactly one row per aircraft, callsign and first contact.
{{ config(tags=['flights']) }}

with scoped as (
    select count(*) as scoped_rows
    from {{ ref('int_flights_scoped') }}
),

flight_keys as (
    select distinct
        icao24,
        callsign,
        first_seen_at
    from {{ ref('int_flights_touching_hubs') }}
),

counted_keys as (
    select count(*) as distinct_keys
    from flight_keys
)

select
    scoped.scoped_rows,
    counted_keys.distinct_keys
from scoped
cross join counted_keys
where scoped.scoped_rows != counted_keys.distinct_keys
