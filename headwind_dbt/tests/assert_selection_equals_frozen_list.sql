-- The selection rule must return exactly the airports and roles frozen with the
-- analysis plan (the planted list on the demo tier). A row here is an airport
-- that the rule and the frozen list disagree on.
with selected as (
    select
        icao,
        role
    from {{ ref('int_airports_ranked') }}
    where role in ('study', 'reserve')
),

frozen as (
    select
        icao,
        role
    from {{ ref(study_airports_seed()) }}
)

select
    coalesce(selected.icao, frozen.icao) as icao,
    selected.role as selected_role,
    frozen.role as frozen_role
from selected
full outer join frozen on selected.icao = frozen.icao
where selected.role is distinct from frozen.role
