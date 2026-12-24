{%- set classes = [
    'thunderstorm', 'snow_ice', 'low_visibility', 'strong_wind', 'marginal', 'benign', 'unknown'
] -%}

with hourly as (
    select * from {{ ref('int_weather_hourly') }}
),

counted as (
    select
        icao,
        cast(year(weather_date) as integer) as year,
        count(*) as hours,
        count(*) filter (where n_reports > 0) as hours_with_report,
        {%- for class in classes %}
        count(*) filter (where class_primary = '{{ class }}') as hours_{{ class }}
        {%- if not loop.last %},{% endif %}
        {%- endfor %}
    from hourly
    group by icao, cast(year(weather_date) as integer)
),

final as (
    select
        icao,
        year,
        hours,
        hours_with_report,
        {%- for class in classes %}
        hours_{{ class }} / hours as share_{{ class }},
        {%- endfor %}
        hours_unknown / hours
        <= {{ var('max_unknown_share_airport_year') }} as in_weather_analysis
    from counted
)

select * from final
