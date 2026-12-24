{{ config(tags=['flights']) }}

with touching as (
    select * from {{ ref('int_flights_touching_hubs') }}
),

airports as (
    select
        icao,
        elevation_m
    from {{ ref('stg_ourairports__airports') }}
),

-- The source repeats some flights: the same aircraft, callsign and first
-- contact with a track cut short. The longest track wins. The remaining
-- columns order the rest, so the choice never depends on row order.
deduplicated as (
    select *
    from touching
    qualify row_number() over (
        partition by icao24, callsign, first_seen_at
        order by
            last_seen_at desc,
            origin_icao asc nulls last,
            destination_icao asc nulls last,
            altitude_last_m asc nulls last,
            altitude_first_m asc nulls last,
            arrival_date asc
    ) = 1
),

keyed as (
    select
        md5(concat_ws(
            '|',
            coalesce(icao24, ''),
            coalesce(callsign, ''),
            coalesce(cast(epoch_us(first_seen_at) as varchar), '')
        )) as flight_id,
        icao24,
        callsign,
        origin_icao,
        destination_icao,
        first_seen_at,
        last_seen_at,
        arrival_date,
        altitude_first_m,
        altitude_last_m,
        cast(date_diff('second', first_seen_at, last_seen_at) as double) / 60 as tracked_minutes
    from deduplicated
),

-- Complete track: both ends are known airports with an elevation, and the first
-- and last altitude lie within the tolerance of the respective elevation. A
-- track that starts or ends at cruise level covers part of the flight only.
flagged as (
    select
        keyed.*,
        keyed.origin_icao is not null and keyed.destination_icao is not null
            as has_both_endpoints,
        coalesce(keyed.origin_icao = keyed.destination_icao, false) as is_self_loop,
        coalesce(
            abs(keyed.altitude_first_m - origin_airports.elevation_m)
            <= {{ var('track_tolerance_m') }}
            and abs(keyed.altitude_last_m - destination_airports.elevation_m)
            <= {{ var('track_tolerance_m') }},
            false
        ) as has_complete_track
    from keyed
    left join airports as origin_airports on keyed.origin_icao = origin_airports.icao
    left join airports as destination_airports on keyed.destination_icao = destination_airports.icao
),

route_medians as (
    select
        origin_icao,
        destination_icao,
        median(tracked_minutes) as route_median_minutes
    from flagged
    where has_complete_track and not is_self_loop
    group by origin_icao, destination_icao
),

-- Duration bounds: absolute, and relative to the median of the directed route.
-- The additive term keeps a long hold on a short route inside the sample.
final as (
    select
        flagged.flight_id,
        flagged.icao24,
        flagged.callsign,
        flagged.origin_icao,
        flagged.destination_icao,
        flagged.first_seen_at,
        flagged.last_seen_at,
        flagged.arrival_date,
        flagged.altitude_first_m,
        flagged.altitude_last_m,
        flagged.tracked_minutes,
        flagged.has_both_endpoints,
        flagged.is_self_loop,
        flagged.has_complete_track,
        route_medians.route_median_minutes,
        coalesce(
            flagged.tracked_minutes >= {{ var('duration_min_minutes') }}
            and flagged.tracked_minutes <= {{ var('duration_max_hours') }} * 60
            and flagged.tracked_minutes
            >= {{ var('route_median_lower_factor') }} * route_medians.route_median_minutes
            and flagged.tracked_minutes <= greatest(
                {{ var('route_median_upper_factor') }} * route_medians.route_median_minutes,
                route_medians.route_median_minutes
                + {{ var('route_median_upper_add_minutes') }}
            ),
            false
        ) as is_duration_in_bounds
    from flagged
    left join route_medians
        on
            flagged.origin_icao = route_medians.origin_icao
            and flagged.destination_icao = route_medians.destination_icao
)

select * from final
