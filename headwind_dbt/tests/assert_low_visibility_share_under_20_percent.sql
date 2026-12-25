-- No airport spends a fifth of a year under 1,500 m of visibility. Visibility
-- read in the wrong unit (miles taken as metres) puts nearly every hour there.
select
    icao,
    year(weather_date) as year,
    avg(cast(class_primary = 'low_visibility' as integer)) as share_low_visibility
from {{ ref('int_weather_hourly') }}
group by icao, year(weather_date)
having avg(cast(class_primary = 'low_visibility' as integer)) >= 0.20
