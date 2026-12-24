-- January and February 2020 came before the traffic collapse, so a sound
-- baseline puts every airport between 0.85 and 1.15 of the same month of its
-- baseline year. A baseline built from flight-row counts fails here: receiver
-- coverage grew during 2019, which lifts early 2020 far above 1.
select
    icao,
    year_month,
    official_movements,
    baseline_movements,
    ratio_to_baseline
from {{ ref('mart_airport_month') }}
where
    year_month in ('2020-01', '2020-02')
    and (ratio_to_baseline is null or ratio_to_baseline not between 0.85 and 1.15)
