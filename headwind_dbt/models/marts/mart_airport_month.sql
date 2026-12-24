{%- set baseline_year = var('baseline_year') -%}

with airports as (
    select icao
    from {{ ref('int_airports_ranked') }}
    where role in ('study', 'reserve')
),

traffic as (
    select * from {{ ref('stg_eurocontrol__airport_traffic') }}
),

overrides as (
    select * from {{ ref('baseline_overrides') }}
),

months as (
    select
        cast(unnest(generate_series(
            cast('{{ var("period_start") }}' as date),
            cast('{{ var("period_end") }}' as date),
            interval 1 month
        )) as date) as month_start
),

-- Official counts are the measure of traffic. Counts of flight rows mix traffic
-- with receiver coverage, so they never enter a baseline.
monthly_movements as (
    select
        icao,
        cast(date_trunc('month', flight_date) as date) as month_start,
        count(*) as days_reported,
        cast(sum(movements) as bigint) as movements,
        cast(sum(arrivals) as bigint) as arrivals,
        cast(sum(departures) as bigint) as departures
    from traffic
    group by icao, cast(date_trunc('month', flight_date) as date)
),

-- The baseline is the same calendar month of 2019, or of the year that the
-- override seed names for that airport and month.
spine as (
    select
        airports.icao,
        months.month_start,
        cast(year(months.month_start) as integer) as year,
        cast(month(months.month_start) as integer) as month_num,
        cast(coalesce(overrides.baseline_year, {{ baseline_year }}) as integer) as baseline_year
    from airports
    cross join months
    left join overrides
        on
            airports.icao = overrides.icao
            and month(months.month_start) = overrides.month_num
),

joined as (
    select
        spine.icao,
        spine.month_start,
        spine.year,
        spine.month_num,
        spine.baseline_year,
        cast(coalesce(current_month.days_reported, 0) as integer) as days_reported,
        coalesce(current_month.movements, 0) as official_movements,
        coalesce(current_month.arrivals, 0) as official_arrivals,
        coalesce(current_month.departures, 0) as official_departures,
        month_2018.movements as movements_2018,
        coalesce(month_2019.movements, 0) as movements_2019,
        coalesce(baseline_month.movements, 0) as baseline_movements
    from spine
    left join monthly_movements as current_month
        on
            spine.icao = current_month.icao
            and spine.month_start = current_month.month_start
    left join monthly_movements as month_2018
        on
            spine.icao = month_2018.icao
            and make_date(2018, spine.month_num, 1) = month_2018.month_start
    left join monthly_movements as month_2019
        on
            spine.icao = month_2019.icao
            and make_date(2019, spine.month_num, 1) = month_2019.month_start
    left join monthly_movements as baseline_month
        on
            spine.icao = baseline_month.icao
            and make_date(spine.baseline_year, spine.month_num, 1) = baseline_month.month_start
),

-- No ratio in 2019: the year is the baseline, and a ratio of a month to itself
-- would read as a measured recovery of exactly 1.
ratios as (
    select
        *,
        case
            when year != {{ baseline_year }} and baseline_movements > 0
                then official_movements / baseline_movements
        end as ratio_to_baseline,
        case
            when year != {{ baseline_year }} and movements_2018 > 0
                then official_movements / movements_2018
        end as ratio_vs_2018,
        case
            when year != {{ baseline_year }} and movements_2018 + movements_2019 > 0
                then official_movements / ((movements_2018 + movements_2019) / 2)
        end as ratio_vs_mean_2018_2019
    from joined
),

final as (
    select
        icao,
        month_start,
        strftime(month_start, '%Y-%m') as year_month,
        year,
        month_num,
        days_reported,
        official_movements,
        official_arrivals,
        official_departures,
        movements_2018,
        movements_2019,
        baseline_year,
        baseline_movements,
        ratio_to_baseline,
        case
            when year = {{ baseline_year }} then '{{ var('load')['baseline_year_band'] }}'
            when ratio_to_baseline >= {{ var('load')['high'] }} then 'high'
            when ratio_to_baseline < {{ var('load')['low'] }} then 'low'
            when ratio_to_baseline is not null then 'mid'
        end as load_band,
        ratio_vs_2018,
        ratio_vs_mean_2018_2019
    from ratios
)

select * from final
