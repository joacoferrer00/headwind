-- Every airport holds the 12 calendar months of each of the four years.
select
    icao,
    year,
    count(*) as months,
    count(distinct month_num) as distinct_months
from {{ ref('mart_airport_month') }}
group by icao, year
having count(*) != 12 or count(distinct month_num) != 12
