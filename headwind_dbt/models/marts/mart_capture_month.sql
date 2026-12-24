{{ config(tags=['flights']) }}

with airports as (
    select icao
    from {{ ref('int_airports_ranked') }}
    where role in ('study', 'reserve')
),

flights as (
    select * from {{ ref('int_flights_scoped') }}
),

days as (
    select * from {{ ref('mart_airport_day') }}
),

gaps as (
    select gap_date
    from {{ ref('known_source_gaps') }}
    where source = 'opensky_flights'
),

-- Both sides are counted by the day of the flight file, the UTC day of last
-- contact, so the monthly totals reconcile to the files.
arrivals as (
    select
        destination_icao as icao,
        cast(date_trunc('month', arrival_date) as date) as month_start,
        count(*) as flights
    from flights
    group by destination_icao, cast(date_trunc('month', arrival_date) as date)
),

departures as (
    select
        origin_icao as icao,
        cast(date_trunc('month', arrival_date) as date) as month_start,
        count(*) as flights
    from flights
    group by origin_icao, cast(date_trunc('month', arrival_date) as date)
),

-- A day that the flight source does not hold cannot be captured, so it leaves
-- the denominator as well.
official as (
    select
        days.icao,
        cast(date_trunc('month', days.flight_date) as date) as month_start,
        cast(count(gaps.gap_date) as integer) as gap_days,
        cast(sum(days.movements) as bigint) as official_movements,
        cast(
            coalesce(sum(days.movements) filter (where gaps.gap_date is null), 0) as bigint
        ) as official_movements_covered
    from days
    left join gaps on days.flight_date = gaps.gap_date
    group by days.icao, cast(date_trunc('month', days.flight_date) as date)
),

joined as (
    select
        official.icao,
        official.month_start,
        cast(year(official.month_start) as integer) as year,
        cast(month(official.month_start) as integer) as month_num,
        coalesce(arrivals.flights, 0) as opensky_arrivals,
        coalesce(departures.flights, 0) as opensky_departures,
        coalesce(arrivals.flights, 0) + coalesce(departures.flights, 0) as opensky_movements,
        official.gap_days,
        official.official_movements,
        official.official_movements_covered
    from official
    inner join airports on official.icao = airports.icao
    left join arrivals
        on
            official.icao = arrivals.icao
            and official.month_start = arrivals.month_start
    left join departures
        on
            official.icao = departures.icao
            and official.month_start = departures.month_start
),

final as (
    select
        joined.icao,
        joined.month_start,
        strftime(joined.month_start, '%Y-%m') as year_month,
        joined.year,
        joined.month_num,
        joined.opensky_arrivals,
        joined.opensky_departures,
        joined.opensky_movements,
        joined.gap_days,
        joined.official_movements,
        joined.official_movements_covered,
        case
            when joined.official_movements_covered > 0
                then joined.opensky_movements / joined.official_movements_covered
        end as capture_ratio,
        baseline.opensky_movements as opensky_movements_2019,
        case
            when
                joined.year != {{ var('baseline_year') }} and baseline.opensky_movements > 0
                then joined.opensky_movements / baseline.opensky_movements
        end as ratio_opensky_raw
    from joined
    inner join joined as baseline
        on
            joined.icao = baseline.icao
            and joined.month_num = baseline.month_num
            and baseline.year = {{ var('baseline_year') }}
)

select * from final
