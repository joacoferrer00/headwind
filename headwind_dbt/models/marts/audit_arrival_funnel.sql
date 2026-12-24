{{ config(tags=['flights']) }}

with hubs as (
    select icao
    from {{ ref('int_airports_ranked') }}
    where role in ('study', 'reserve')
),

arrivals as (
    select
        flights.*,
        date_trunc('hour', flights.last_seen_at) as event_hour_at
    from {{ ref('int_flights_scoped') }} as flights
    inner join hubs on flights.destination_icao = hubs.icao
),

weather_hourly as (
    select * from {{ ref('int_weather_hourly') }}
),

-- Exposure is read for every scoped arrival, kept or not, so the funnel shows
-- which weather the lost flights landed in.
exposed as (
    select
        arrivals.destination_icao as icao,
        cast(year(cast(arrivals.last_seen_at as date)) as integer) as year,
        {{ worst_weather_class('event_hour.class_primary', 'hour_before.class_primary') }}
            as exposure_primary,
        not arrivals.is_self_loop as passes_2,
        arrivals.origin_icao is not null as passes_3,
        arrivals.has_complete_track as passes_4,
        arrivals.is_duration_in_bounds as passes_5
    from arrivals
    left join weather_hourly as event_hour
        on
            arrivals.destination_icao = event_hour.icao
            and arrivals.event_hour_at = event_hour.hour_utc_at
    left join weather_hourly as hour_before
        on
            arrivals.destination_icao = hour_before.icao
            and arrivals.event_hour_at - interval 1 hour = hour_before.hour_utc_at
),

grouped as (
    select
        icao,
        year,
        case
            when
                exposure_primary in (
                    'thunderstorm', 'snow_ice', 'low_visibility', 'strong_wind'
                )
                then 'adverse'
            when exposure_primary = 'benign' then 'benign'
            else 'other'
        end as exposure_group,
        passes_2,
        passes_2 and passes_3 as passes_3,
        passes_2 and passes_3 and passes_4 as passes_4,
        passes_2 and passes_3 and passes_4 and passes_5 as passes_5,
        passes_2 and passes_3 and passes_4 and passes_5 and exposure_primary != 'unknown'
            as passes_6
    from exposed
),

counted as (
    select
        icao,
        year,
        exposure_group,
        count(*) as n_1,
        count(*) filter (where passes_2) as n_2,
        count(*) filter (where passes_3) as n_3,
        count(*) filter (where passes_4) as n_4,
        count(*) filter (where passes_5) as n_5,
        count(*) filter (where passes_6) as n_6
    from grouped
    group by icao, year, exposure_group
),

step_names as (
    select
        unnest([1, 2, 3, 4, 5, 6]) as step,
        unnest([
            'scoped_arrivals',
            'not_self_loop',
            'origin_resolved',
            'complete_track',
            'duration_in_bounds',
            'weather_known'
        ]) as step_name
),

years as (
    select
        unnest(range(
            year(cast('{{ var("period_start") }}' as date)),
            year(cast('{{ var("period_end") }}' as date)) + 1
        )) as year
),

exposure_groups as (
    select unnest(['adverse', 'benign', 'other']) as exposure_group
),

spine as (
    select
        hubs.icao,
        years.year,
        exposure_groups.exposure_group,
        step_names.step,
        step_names.step_name
    from hubs
    cross join years
    cross join exposure_groups
    cross join step_names
),

final as (
    select
        spine.icao,
        cast(spine.year as integer) as year,
        spine.exposure_group,
        cast(spine.step as integer) as step,
        spine.step_name,
        coalesce(
            case spine.step
                when 1 then counted.n_1
                when 2 then counted.n_2
                when 3 then counted.n_3
                when 4 then counted.n_4
                when 5 then counted.n_5
                when 6 then counted.n_6
            end,
            0
        ) as n_flights
    from spine
    left join counted
        on
            spine.icao = counted.icao
            and spine.year = counted.year
            and spine.exposure_group = counted.exposure_group
)

select * from final
