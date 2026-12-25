-- The published gaps again, from the marts, in one plain query.
--
-- It shares no code with headwind.analysis: a cell mean on each side, their
-- difference, and an average weighted by n1 * n0 / (n1 + n0). It covers point
-- estimates and counts. Intervals and verdicts are outside it.
with
sides as (
    -- Arrivals and departures: the kind of weather against a clear day.
    select
        f.hub_role as role,
        k.kind,
        f.hub_icao,
        f.route_key,
        f.year_month,
        f.block_6h,
        f.load_band,
        f.tracked_minutes_wins as minutes,
        f.exposure_primary <> 'benign' as treated
    from main.mart_flights_at_hub as f
    inner join (
        values
        ('pooled', 'thunderstorm'),
        ('pooled', 'low_visibility'),
        ('pooled', 'benign'),
        ('thunderstorm', 'thunderstorm'),
        ('thunderstorm', 'benign'),
        ('low_visibility', 'low_visibility'),
        ('low_visibility', 'benign'),
        ('snow_ice', 'snow_ice'),
        ('snow_ice', 'benign'),
        ('strong_wind', 'strong_wind'),
        ('strong_wind', 'benign')
    ) as k (kind, exposure) on f.exposure_primary = k.exposure
    where
        f.hub_airport_role = 'study'
        and (f.exposure_primary <> 'benign' or f.hub_day_adverse_hours = 0)
    union all
    -- Placebo: clear arrivals only, sorted by the weather of a week later.
    select
        'placebo',
        k.kind,
        f.hub_icao,
        f.route_key,
        f.year_month,
        f.block_6h,
        f.load_band,
        f.tracked_minutes_wins,
        f.exposure_plus7d in ('thunderstorm', 'low_visibility')
    from main.mart_flights_at_hub as f
    cross join (values ('pooled'), ('thunderstorm'), ('low_visibility')) as k (kind)
    where
        f.hub_airport_role = 'study'
        and f.hub_role = 'arrival'
        and f.exposure_primary = 'benign'
        and f.hub_day_adverse_hours = 0
        and f.exposure_plus7d <> 'unknown'
        and (
            k.kind in ('pooled', f.exposure_plus7d)
            or f.exposure_plus7d not in ('thunderstorm', 'low_visibility')
        )
),

cells as (
    select
        role,
        kind,
        hub_icao,
        route_key,
        load_band,
        year_month,
        count(*) filter (where treated) as n1,
        count(*) filter (where not treated) as n0,
        avg(minutes) filter (where treated)
        - avg(minutes) filter (where not treated) as gap,
        n1 * n0 / (n1 + n0) as weight
    from sides
    group by role, kind, hub_icao, route_key, load_band, year_month, block_6h
    having n1 > 0 and n0 > 0
),

-- Busy against quiet: every busy month, then only those after February 2020.
paired as (
    select
        c.*,
        p.comparison,
        bool_or(c.load_band = 'high') over route
        and bool_or(c.load_band = 'low') over route as in_both
    from cells as c
    cross join (values ('all'), ('later')) as p (comparison)
    where
        c.role in ('arrival', 'placebo')
        and c.kind in ('thunderstorm', 'low_visibility')
        and c.load_band in ('high', 'low')
        and (
            p.comparison = 'all'
            or c.load_band = 'low'
            or c.year_month > '2020-02'
        )
    window route as (partition by p.comparison, c.role, c.kind, c.route_key)
),

by_kind as (
    select
        comparison,
        role,
        kind,
        sum(weight * gap) filter (where load_band = 'high')
        / sum(weight) filter (where load_band = 'high') as high,
        sum(weight * gap) filter (where load_band = 'low')
        / sum(weight) filter (where load_band = 'low') as low,
        sum(n1) filter (where load_band = 'high') as high_n1,
        sum(n1) filter (where load_band = 'low') as low_n1,
        sum(n0) filter (where load_band = 'high') as high_n0,
        sum(n0) filter (where load_band = 'low') as low_n0
    from paired
    where in_both
    group by comparison, role, kind
),

-- The share of each kind among the bad-weather arrivals of the busy months.
shares as (
    select
        kind,
        high_n1 / sum(high_n1) over () as share
    from by_kind
    where comparison = 'all' and role = 'arrival'
),

combined as (
    select
        b.comparison,
        b.role,
        sum(s.share * b.high) as high,
        sum(s.share * b.low) as low,
        sum(b.high_n1) as high_n1,
        sum(b.low_n1) as low_n1,
        sum(b.high_n0) as high_n0,
        sum(b.low_n0) as low_n0
    from by_kind as b
    inner join shares as s on b.kind = s.kind
    group by b.comparison, b.role
),

airport_months as (
    select
        a.icao,
        a.year_month,
        a.load_band,
        sum(a.arrivals) filter (where a.day_class like 'adverse%') as w1,
        sum(a.arrivals) filter (where a.day_class = 'benign') as w0,
        sum(a.delay_total_min) filter (where a.day_class like 'adverse%') / w1
        - sum(a.delay_total_min) filter (where a.day_class = 'benign') / w0 as gap,
        w1 * w0 / (w1 + w0) as weight,
        count(*) filter (where a.day_class like 'adverse%') as n1,
        count(*) filter (where a.day_class = 'benign') as n0
    from main.mart_airport_day as a
    inner join main.dim_airport as d on a.icao = d.icao
    where d.role = 'study' and a.arrivals > 0
    group by a.icao, a.year_month, a.load_band
    having w1 > 0 and w0 > 0
)

select 'penalty' as file, kind as scope, load_band as band, role,
    sum(weight * gap) / sum(weight) as estimate, sum(n1) as n1, sum(n0) as n0
from cells
where role <> 'placebo' or kind = 'pooled'
group by kind, load_band, role
union all
select 'penalty', hub_icao, 'high', 'arrival',
    sum(weight * gap) / sum(weight), sum(n1), sum(n0)
from cells
where role = 'arrival' and kind = 'pooled' and load_band = 'high'
group by hub_icao
union all
select 'penalty', 'l_class:' || kind, 'difference', 'arrival',
    high - low, high_n1 + low_n1, high_n0 + low_n0
from by_kind
where comparison = 'all' and role = 'arrival'
union all
select 'penalty', 'l_standardised', b.band, c.role,
    case b.band when 'high' then c.high when 'low' then c.low else c.high - c.low end,
    case b.band
        when 'high' then c.high_n1 when 'low' then c.low_n1 else c.high_n1 + c.low_n1
    end,
    case b.band
        when 'high' then c.high_n0 when 'low' then c.low_n0 else c.high_n0 + c.low_n0
    end
from combined as c
cross join (values ('high'), ('low'), ('difference')) as b (band)
where c.comparison = 'all'
union all
select 'sensitivity', 'L', 'high_after_shock_minus_low', null,
    high - low, high_n1 + low_n1, null
from combined
where comparison = 'later' and role = 'arrival'
union all
select 'sensitivity', 'L',
    case a.comparison
        when 'all' then 'difference_net_of_placebo'
        else 'high_after_shock_minus_low_net_of_placebo'
    end,
    null,
    (a.high - a.low) - (p.high - p.low),
    a.high_n1 + a.low_n1 + p.high_n1 + p.low_n1,
    null
from combined as a
inner join combined as p on a.comparison = p.comparison
where a.role = 'arrival' and p.role = 'placebo'
union all
select 'ground', 'pooled', load_band, null,
    sum(weight * gap) / sum(weight), sum(n1), sum(n0)
from airport_months
group by load_band
order by 1, 2, 3, 4
