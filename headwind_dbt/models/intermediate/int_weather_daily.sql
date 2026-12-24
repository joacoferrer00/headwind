{%- set classes = [
    'thunderstorm', 'snow_ice', 'low_visibility', 'strong_wind', 'marginal', 'benign', 'unknown'
] -%}
{%- set adverse_classes = classes[:4] -%}

with hourly as (
    select
        *,
        hour(hour_utc_at) between {{ var('window_first_hour_utc') }}
        and {{ var('window_last_hour_utc') }} as is_window_hour,
        class_primary in (
            'thunderstorm', 'snow_ice', 'low_visibility', 'strong_wind'
        ) as is_adverse_hour
    from {{ ref('int_weather_hourly') }}
),

counted as (
    select
        icao,
        weather_date,
        {%- for class in classes %}
        cast(
            count(*) filter (where is_window_hour and class_primary = '{{ class }}') as integer
        ) as window_hours_{{ class }},
        {%- endfor %}
        cast(count(*) filter (where is_adverse_hour) as integer) as adverse_hours_any
    from hourly
    group by icao, weather_date
),

-- Registered precedence: adverse, unknown, marginal, benign. Among adverse
-- classes that qualify, the worst one names the day.
final as (
    select
        icao,
        weather_date,
        {%- for class in classes %}
        window_hours_{{ class }},
        {%- endfor %}
        adverse_hours_any,
        case
            {%- for class in adverse_classes %}
            when window_hours_{{ class }} >= {{ var('min_hours') }} then 'adverse_{{ class }}'
            {%- endfor %}
            when
                window_hours_unknown > {{ var('max_unknown_share') }} * (
                    {{ var('window_last_hour_utc') }} - {{ var('window_first_hour_utc') }} + 1
                )
                then 'unknown'
            when
                window_hours_thunderstorm + window_hours_snow_ice + window_hours_low_visibility
                + window_hours_strong_wind + window_hours_marginal >= {{ var('min_hours') }}
                then 'marginal'
            else 'benign'
        end as day_class
    from counted
)

select * from final
