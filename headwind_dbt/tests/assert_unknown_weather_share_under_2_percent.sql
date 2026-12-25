-- Documented warning: an airport-year with 2% or more of its hours without a
-- METAR report is worth a look. The analysis rule is separate and looser: an
-- airport-year leaves the weather analyses above 10% (mart_weather_coverage).
{{ config(severity='warn') }}

select
    icao,
    year(weather_date) as year,
    avg(cast(class_primary = 'unknown' as integer)) as share_unknown
from {{ ref('int_weather_hourly') }}
group by icao, year(weather_date)
having avg(cast(class_primary = 'unknown' as integer)) >= 0.02
