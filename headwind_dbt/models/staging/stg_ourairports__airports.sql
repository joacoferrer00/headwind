with source as (
    select * from {{ source('bronze', 'airports') }}
),

final as (
    select
        ident as icao,
        type as airport_type,
        name as airport_name,
        municipality,
        iso_country,
        nullif(trim(iata_code), '') as iata,
        elevation_ft * 0.3048 as elevation_m,
        latitude_deg,
        longitude_deg
    from source
)

select * from final
