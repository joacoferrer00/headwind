-- Both rankings run from 1 without a hole or a tie: the overall rank over every
-- airport and the eligible rank over airports in scope that pass continuity.
select
    count(*) as airports,
    max(rank_all) as largest_rank_all,
    count(distinct rank_all) as distinct_rank_all,
    count(rank_eligible) as eligible_airports,
    max(rank_eligible) as largest_rank_eligible,
    count(distinct rank_eligible) as distinct_rank_eligible
from {{ ref('int_airports_ranked') }}
having
    min(rank_all) != 1
    or max(rank_all) != count(*)
    or count(distinct rank_all) != count(*)
    or min(rank_eligible) != 1
    or max(rank_eligible) != count(rank_eligible)
    or count(distinct rank_eligible) != count(rank_eligible)
    or count(rank_eligible) != count(*) filter (where in_scope and passes_continuity)
