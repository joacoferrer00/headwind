with ranked as (
    select * from {{ ref('int_airports_ranked') }}
    where role in ('study', 'reserve')
),

reference as (
    select * from {{ ref('stg_ourairports__airports') }}
),

labels as (
    select * from {{ ref('airport_labels') }}
),

final as (
    select
        ranked.icao,
        reference.iata,
        coalesce(labels.city_label, reference.municipality) as city_label,
        reference.airport_name,
        ranked.state_name as country,
        reference.iso_country,
        ranked.role,
        cast(ranked.rank_eligible as integer) as rank_eligible,
        ranked.movements_2019,
        reference.elevation_m,
        reference.latitude_deg,
        reference.longitude_deg
    from ranked
    left join reference on ranked.icao = reference.icao
    left join labels on ranked.icao = labels.icao
)

select * from final
