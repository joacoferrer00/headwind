-- Every month holds each of its calendar days, except the days that the seed
-- known_source_gaps lists for the flight source. A missing day that is not
-- listed fails, and so does a listed day that holds rows.
{{ config(tags=['flights']) }}

with profile as (
    select
        *,
        cast(strptime(year_month || '-01', '%Y-%m-%d') as date) as month_start
    from {{ ref('int_flights_monthly_profile') }}
),

gaps as (
    select
        strftime(gap_date, '%Y-%m') as year_month,
        count(*) as gap_days
    from {{ ref('known_source_gaps') }}
    where source = 'opensky_flights'
    group by strftime(gap_date, '%Y-%m')
)

select
    profile.year_month,
    profile.distinct_days,
    day(last_day(profile.month_start)) as calendar_days,
    coalesce(gaps.gap_days, 0) as gap_days
from profile
left join gaps on profile.year_month = gaps.year_month
where
    profile.distinct_days
    != day(last_day(profile.month_start)) - coalesce(gaps.gap_days, 0)
