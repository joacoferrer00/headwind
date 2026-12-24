with traffic as (
    select * from {{ ref('stg_eurocontrol__airport_traffic') }}
    where year(flight_date) = 2019
),

scope_countries as (
    select * from {{ ref('scope_countries') }}
),

airports as (
    select
        icao,
        arg_max(airport_name, flight_date) as airport_name,
        arg_max(state_name, flight_date) as state_name,
        cast(sum(movements) as bigint) as movements_2019,
        count(*) as days_2019
    from traffic
    group by icao
),

calendar_months as (
    select unnest(range(1, 13)) as month_num
),

-- A month without a row counts as zero movements.
monthly as (
    select
        airports.icao,
        calendar_months.month_num,
        coalesce(sum(traffic.movements), 0) as movements
    from airports
    cross join calendar_months
    left join traffic
        on
            airports.icao = traffic.icao
            and calendar_months.month_num = month(traffic.flight_date)
    group by airports.icao, calendar_months.month_num
),

continuity as (
    select
        icao,
        median(movements) as median_month,
        min(movements) as smallest_month,
        max(movements) as largest_month
    from monthly
    group by icao
),

flagged as (
    select
        airports.icao,
        airports.airport_name,
        airports.state_name,
        airports.movements_2019,
        airports.days_2019,
        case
            when continuity.median_month > 0
                then continuity.smallest_month / continuity.median_month
        end as min_month_ratio,
        case
            when continuity.median_month > 0
                then continuity.largest_month / continuity.median_month
        end as max_month_ratio,
        scope_countries.state_name is not null as in_scope
    from airports
    inner join continuity on airports.icao = continuity.icao
    left join scope_countries on airports.state_name = scope_countries.state_name
),

checked as (
    select
        *,
        coalesce(
            days_2019 >= {{ var('min_days_reported') }}
            and min_month_ratio >= {{ var('min_month_ratio') }}
            and max_month_ratio <= {{ var('max_month_ratio') }},
            false
        ) as passes_continuity
    from flagged
),

ranked as (
    select
        *,
        row_number() over (order by movements_2019 desc, icao asc) as rank_all,
        case
            when in_scope and passes_continuity
                then row_number() over (
                    partition by in_scope and passes_continuity
                    order by movements_2019 desc, icao asc
                )
        end as rank_eligible
    from checked
),

final as (
    select
        icao,
        airport_name,
        state_name,
        movements_2019,
        days_2019,
        min_month_ratio,
        max_month_ratio,
        in_scope,
        passes_continuity,
        rank_all,
        rank_eligible,
        case
            when rank_eligible <= {{ var('n_study') }} then 'study'
            when rank_eligible <= {{ var('n_study') + var('n_reserve') }} then 'reserve'
            else 'none'
        end as role,
        case
            when not in_scope then 'out_of_scope'
            when not passes_continuity then 'fails_continuity'
            when rank_eligible <= {{ var('n_study') }} then 'selected'
            when rank_eligible <= {{ var('n_study') + var('n_reserve') }} then 'reserve'
            else 'below_reserve'
        end as reason
    from ranked
)

select * from final
