-- The capture denominator is the official count of the month without the days
-- listed in known_source_gaps, and the full month where no day is listed.
{{ config(tags=['flights']) }}

with capture as (
    select * from {{ ref('mart_capture_month') }}
),

gap_movements as (
    select
        airport_days.icao,
        airport_days.year_month,
        count(*) as gap_days,
        sum(airport_days.movements) as movements
    from {{ ref('mart_airport_day') }} as airport_days
    inner join {{ ref('known_source_gaps') }} as gaps
        on
            airport_days.flight_date = gaps.gap_date
            and gaps.source = 'opensky_flights'
    group by airport_days.icao, airport_days.year_month
)

select
    capture.icao,
    capture.year_month,
    capture.gap_days,
    capture.official_movements,
    capture.official_movements_covered,
    gap_movements.movements as gap_day_movements
from capture
left join gap_movements
    on
        capture.icao = gap_movements.icao
        and capture.year_month = gap_movements.year_month
where
    capture.gap_days != coalesce(gap_movements.gap_days, 0)
    or capture.official_movements_covered
    != capture.official_movements - coalesce(gap_movements.movements, 0)
