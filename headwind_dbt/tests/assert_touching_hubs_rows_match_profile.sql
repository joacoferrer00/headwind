-- The two scans of the flight files agree: the rows kept for the study and
-- reserve airports equal the rows that the monthly profile counted for them.
{{ config(tags=['flights']) }}

with kept as (
    select count(*) as kept_rows
    from {{ ref('int_flights_touching_hubs') }}
),

profiled as (
    select sum(rows_touching_hubs) as profiled_rows
    from {{ ref('int_flights_monthly_profile') }}
)

select
    kept.kept_rows,
    profiled.profiled_rows
from kept
cross join profiled
where kept.kept_rows is distinct from profiled.profiled_rows
