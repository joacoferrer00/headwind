{{ config(tags=['flights']) }}

{%- set schemes = ['primary', 'lenient', 'strict'] -%}

-- The registered sample: complete tracks between two different, resolved
-- airports, with a duration inside the bounds.
with flights as (
    select * from {{ ref('int_flights_scoped') }}
    where
        has_both_endpoints
        and not is_self_loop
        and has_complete_track
        and is_duration_in_bounds
),

hubs as (
    select
        icao,
        role
    from {{ ref('int_airports_ranked') }}
    where role in ('study', 'reserve')
),

weather_hourly as (
    select * from {{ ref('int_weather_hourly') }}
),

weather_daily as (
    select * from {{ ref('int_weather_daily') }}
),

months as (
    select * from {{ ref('mart_airport_month') }}
),

-- One row per flight and hub role. A flight between two hubs is an arrival at
-- its destination and a departure at its origin.
hub_events as (
    select
        flights.flight_id,
        hubs.icao as hub_icao,
        hubs.role as hub_airport_role,
        'arrival' as hub_role,
        flights.origin_icao as partner_icao,
        flights.origin_icao || '-' || flights.destination_icao as route_key,
        flights.last_seen_at as event_at,
        flights.tracked_minutes
    from flights
    inner join hubs on flights.destination_icao = hubs.icao

    union all

    select
        flights.flight_id,
        hubs.icao as hub_icao,
        hubs.role as hub_airport_role,
        'departure' as hub_role,
        flights.destination_icao as partner_icao,
        flights.origin_icao || '-' || flights.destination_icao as route_key,
        flights.first_seen_at as event_at,
        flights.tracked_minutes
    from flights
    inner join hubs on flights.origin_icao = hubs.icao
),

timed as (
    select
        *,
        date_trunc('hour', event_at) as event_hour_at,
        cast(event_at as date) as event_date
    from hub_events
),

-- Exposure is the worst class at the hub over the event hour and the hour
-- before. The placebo reads the same two clock hours 7 days later.
exposed as (
    select
        timed.*,
        event_hour.hour_utc_at as matched_weather_hour,
        {%- for scheme in schemes %}
        {{ worst_weather_class('event_hour.class_' ~ scheme, 'hour_before.class_' ~ scheme) }}
            as exposure_{{ scheme }},
        {%- endfor %}
        coalesce(event_hour.class_primary, 'unknown') as exposure_hour_only,
        {{ worst_weather_class('placebo_hour.class_primary', 'placebo_before.class_primary') }}
            as exposure_plus7d
    from timed
    left join weather_hourly as event_hour
        on
            timed.hub_icao = event_hour.icao
            and timed.event_hour_at = event_hour.hour_utc_at
    left join weather_hourly as hour_before
        on
            timed.hub_icao = hour_before.icao
            and timed.event_hour_at - interval 1 hour = hour_before.hour_utc_at
    left join weather_hourly as placebo_hour
        on
            timed.hub_icao = placebo_hour.icao
            and timed.event_hour_at + interval {{ var('lag_days') }} day
            = placebo_hour.hour_utc_at
    left join weather_hourly as placebo_before
        on
            timed.hub_icao = placebo_before.icao
            and timed.event_hour_at + interval {{ var('lag_days') }} day
            - interval 1 hour
            = placebo_before.hour_utc_at
),

weather_known as (
    select * from exposed
    where exposure_primary != 'unknown'
),

-- A flight between two hubs has two rows and counts once in the route bounds.
kept_flights as (
    select distinct
        flight_id,
        route_key,
        tracked_minutes
    from weather_known
),

-- Winsorising bounds per directed route, over the flights kept.
route_bounds as (
    select
        route_key,
        quantile_cont(tracked_minutes, {{ var('winsor_lower_percentile') }} / 100)
            as lower_minutes,
        quantile_cont(tracked_minutes, {{ var('winsor_upper_percentile') }} / 100)
            as upper_minutes
    from kept_flights
    group by route_key
),

final as (
    select
        weather_known.flight_id,
        weather_known.hub_icao,
        weather_known.hub_airport_role,
        weather_known.hub_role,
        weather_known.partner_icao,
        weather_known.route_key,
        weather_known.event_at,
        weather_known.event_date,
        strftime(weather_known.event_at, '%Y-%m') as year_month,
        cast(hour(weather_known.event_at) as integer) as hour_utc,
        cast(hour(weather_known.event_at) // {{ var('block_hours') }} as integer) as block_6h,
        cast(
            isoyear(weather_known.event_at) * 100 + weekofyear(weather_known.event_at) as integer
        ) as iso_year_week,
        weather_known.tracked_minutes,
        least(
            greatest(weather_known.tracked_minutes, route_bounds.lower_minutes),
            route_bounds.upper_minutes
        ) as tracked_minutes_wins,
        weather_known.exposure_primary,
        weather_known.exposure_lenient,
        weather_known.exposure_strict,
        weather_known.exposure_hour_only,
        weather_known.exposure_plus7d,
        weather_daily.adverse_hours_any as hub_day_adverse_hours,
        weather_daily.day_class,
        months.load_band,
        weather_known.matched_weather_hour
    from weather_known
    inner join route_bounds on weather_known.route_key = route_bounds.route_key
    inner join weather_daily
        on
            weather_known.hub_icao = weather_daily.icao
            and weather_known.event_date = weather_daily.weather_date
    inner join months
        on
            weather_known.hub_icao = months.icao
            and date_trunc('month', weather_known.event_date) = months.month_start
)

select * from final
