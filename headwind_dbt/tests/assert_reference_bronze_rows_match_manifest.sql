-- A converted reference file holds exactly the rows that ingestion counted in
-- its source files and recorded in the manifest: no converter drops or repeats
-- a row. The flight list has the same check per month
-- (assert_profile_rows_match_manifest). A row here is a source where the two
-- counts differ, or a source with no file in the manifest.
with bronze as (
    select
        'eurocontrol_airport_traffic' as source_name,
        count(*) as bronze_rows
    from {{ source('bronze', 'airport_traffic') }}
    union all
    select
        'eurocontrol_airport_delay' as source_name,
        count(*) as bronze_rows
    from {{ source('bronze', 'airport_delay') }}
    union all
    select
        'iem_metar' as source_name,
        count(*) as bronze_rows
    from {{ source('bronze', 'metar') }}
    union all
    select
        'ourairports_airports' as source_name,
        count(*) as bronze_rows
    from {{ source('bronze', 'airports') }}
),

manifest as (
    select
        source_name,
        sum(file_rows) as manifest_rows
    from {{ ref('stg_headwind__manifest') }}
    group by source_name
)

select
    bronze.source_name,
    bronze.bronze_rows,
    manifest.manifest_rows
from bronze
left join manifest on bronze.source_name = manifest.source_name
where bronze.bronze_rows is distinct from manifest.manifest_rows
