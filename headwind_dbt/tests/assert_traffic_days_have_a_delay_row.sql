-- The day mart reads a missing delay figure as zero when the traffic file holds
-- arrivals. That is right for a blank cell and wrong for a day the delay file
-- lacks. Every day with arrivals at a study or reserve airport, inside the study
-- period, must therefore have a row in the delay file. A row here is a day
-- without one.
select
    traffic.icao,
    traffic.flight_date,
    traffic.arrivals
from {{ ref('stg_eurocontrol__airport_traffic') }} as traffic
inner join {{ ref('int_airports_ranked') }} as airports
    on traffic.icao = airports.icao
left join {{ ref('stg_eurocontrol__airport_delay') }} as delay
    on
        traffic.icao = delay.icao
        and traffic.flight_date = delay.flight_date
where
    airports.role in ('study', 'reserve')
    and traffic.flight_date
    between cast('{{ var("period_start") }}' as date)
    and cast('{{ var("period_end") }}' as date)
    and traffic.arrivals > 0
    and delay.icao is null
