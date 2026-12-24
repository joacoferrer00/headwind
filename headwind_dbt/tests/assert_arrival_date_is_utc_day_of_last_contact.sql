-- The publisher's `day` is the UTC day of last contact. Reading the timestamp
-- in any other session time zone moves late-evening flights to the next day, so
-- this test fails on every tier unless the session is pinned to UTC.
{{ config(tags=['flights']) }}

select
    arrival_date,
    cast(last_seen_at as date) as last_contact_date,
    count(*) as flights
from {{ ref('int_flights_touching_hubs') }}
where cast(last_seen_at as date) is distinct from arrival_date
group by arrival_date, cast(last_seen_at as date)
