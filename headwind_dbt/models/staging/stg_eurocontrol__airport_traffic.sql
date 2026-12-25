with source as (
    select * from {{ source('bronze', 'airport_traffic') }}
),

-- The 2022 file holds one row twice, equal in every column (docs/DATA.md).
final as (
    select distinct
        apt_icao as icao,
        flt_date as flight_date,
        apt_name as airport_name,
        state_name,
        flt_dep_1 as departures,
        flt_arr_1 as arrivals,
        flt_tot_1 as movements
    from source
)

select * from final
