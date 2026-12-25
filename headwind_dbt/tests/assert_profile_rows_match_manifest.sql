-- Every month of the flight list holds exactly the rows that ingestion counted
-- and recorded in the manifest. A row here is a month that is missing on one
-- side or differs.
{{ config(tags=['flights']) }}

with profile as (
    select * from {{ ref('int_flights_monthly_profile') }}
),

manifest as (
    select
        file_month,
        file_rows
    from {{ ref('stg_headwind__manifest') }}
    where source_name = 'opensky_flights'
)

select
    coalesce(profile.year_month, manifest.file_month) as year_month,
    profile.file_rows as profile_rows,
    manifest.file_rows as manifest_rows
from profile
full outer join manifest on profile.year_month = manifest.file_month
where profile.file_rows is distinct from manifest.file_rows
