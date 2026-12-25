with airports as (
    select icao
    from {{ ref('int_airports_ranked') }}
    where role in ('study', 'reserve')
),

reports as (
    select * from {{ ref('stg_iem__metar') }}
),

hours as (
    select
        unnest(generate_series(
            cast('{{ var("period_start") }}' as timestamp with time zone),
            cast('{{ var("period_end") }}' as timestamp with time zone) + interval 23 hour,
            interval 1 hour
        )) as hour_utc_at
),

classified as (
    select
        icao,
        date_trunc('hour', report_at) as hour_utc_at,
        visibility_m,
        {{ classify_weather('primary') }} as class_primary,
        {{ classify_weather('lenient') }} as class_lenient,
        {{ classify_weather('strict') }} as class_strict
    from reports
),

-- An airport-hour takes the worst report of the hour.
hourly as (
    select
        icao,
        hour_utc_at,
        count(*) as n_reports,
        min(visibility_m) as min_visibility_m,
        arg_min(class_primary, {{ weather_severity('class_primary') }}) as class_primary,
        arg_min(class_lenient, {{ weather_severity('class_lenient') }}) as class_lenient,
        arg_min(class_strict, {{ weather_severity('class_strict') }}) as class_strict
    from classified
    group by icao, hour_utc_at
),

-- An hour without a report is unknown. It is never folded into benign.
final as (
    select
        airports.icao,
        hours.hour_utc_at,
        cast(hours.hour_utc_at as date) as weather_date,
        coalesce(hourly.n_reports, 0) as n_reports,
        hourly.min_visibility_m,
        coalesce(hourly.class_primary, 'unknown') as class_primary,
        coalesce(hourly.class_lenient, 'unknown') as class_lenient,
        coalesce(hourly.class_strict, 'unknown') as class_strict
    from airports
    cross join hours
    left join hourly
        on
            airports.icao = hourly.icao
            and hours.hour_utc_at = hourly.hour_utc_at
)

select * from final
