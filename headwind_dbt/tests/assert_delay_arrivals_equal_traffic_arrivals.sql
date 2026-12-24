-- The delay file repeats the arrivals of the traffic file, and the day mart
-- reads a blank delay cell as zero only when the traffic file holds arrivals.
-- At the study and reserve airports every day of the delay file must therefore
-- have a traffic row with the same arrivals. A row here is a day that has none
-- or differs.
with airports as (
    select icao
    from {{ ref('int_airports_ranked') }}
    where role in ('study', 'reserve')
),

delay as (
    select * from {{ ref('stg_eurocontrol__airport_delay') }}
),

traffic as (
    select * from {{ ref('stg_eurocontrol__airport_traffic') }}
)

select
    delay.icao,
    delay.flight_date,
    delay.arrivals as delay_arrivals,
    traffic.arrivals as traffic_arrivals
from delay
inner join airports on delay.icao = airports.icao
left join traffic
    on
        delay.icao = traffic.icao
        and delay.flight_date = traffic.flight_date
where delay.arrivals is distinct from traffic.arrivals
