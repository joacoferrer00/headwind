{{ config(tags=['flights']) }}

with source as (
    select * from {{ source('bronze', 'flights') }}
),

final as (
    select
        icao24,
        callsign,
        origin as origin_icao,
        destination as destination_icao,
        firstseen as first_seen_at,
        lastseen as last_seen_at,
        cast(day as date) as arrival_date,
        altitude_1 as altitude_first_m,
        altitude_2 as altitude_last_m,
        month as file_month
    from source
)

select * from final
