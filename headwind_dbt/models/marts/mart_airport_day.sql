with airports as (
    select icao
    from {{ ref('int_airports_ranked') }}
    where role in ('study', 'reserve')
),

traffic as (
    select * from {{ ref('stg_eurocontrol__airport_traffic') }}
),

delay as (
    select * from {{ ref('stg_eurocontrol__airport_delay') }}
),

weather_daily as (
    select * from {{ ref('int_weather_daily') }}
),

months as (
    select * from {{ ref('mart_airport_month') }}
),

dates as (
    select
        cast(unnest(generate_series(
            cast('{{ var("period_start") }}' as date),
            cast('{{ var("period_end") }}' as date),
            interval 1 day
        )) as date) as flight_date
),

-- An airport-day without an official row is kept with zero counts, so a closed
-- airport stays in every denominator.
final as (
    select
        airports.icao,
        dates.flight_date,
        cast(year(dates.flight_date) as integer) as year,
        strftime(dates.flight_date, '%Y-%m') as year_month,
        cast(
            isoyear(dates.flight_date) * 100 + weekofyear(dates.flight_date) as integer
        ) as iso_year_week,
        traffic.icao is not null as official_row_present,
        coalesce(traffic.departures, 0) as departures,
        coalesce(traffic.arrivals, 0) as arrivals,
        coalesce(traffic.movements, 0) as movements,
        coalesce(delay.is_regulated, false) as delay_regulated,
        {{ blank_delay_as_zero('delay.delay_total_min', 'traffic.arrivals') }} as delay_total_min,
        {{ blank_delay_as_zero('delay.delay_weather_min', 'traffic.arrivals') }}
            as delay_weather_min,
        {{ blank_delay_as_zero('delay.delayed_arrivals', 'traffic.arrivals') }} as delayed_arrivals,
        weather_daily.day_class,
        weather_daily.adverse_hours_any,
        months.load_band
    from airports
    cross join dates
    inner join weather_daily
        on
            airports.icao = weather_daily.icao
            and dates.flight_date = weather_daily.weather_date
    inner join months
        on
            airports.icao = months.icao
            and date_trunc('month', dates.flight_date) = months.month_start
    left join traffic
        on
            airports.icao = traffic.icao
            and dates.flight_date = traffic.flight_date
    left join delay
        on
            airports.icao = delay.icao
            and dates.flight_date = delay.flight_date
)

select * from final
